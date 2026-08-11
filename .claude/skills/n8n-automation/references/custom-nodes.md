# Building custom n8n nodes

Two styles exist. **Declarative** (routing metadata, no execute method) for plain REST integrations; **programmatic** (an `execute()` you write) when you need transformation logic, pagination loops, binary handling, or non-HTTP work. Prefer declarative until forced off it.

## Package skeleton (community node)

```
n8n-nodes-acme/
├── package.json          # "n8n" block registers compiled nodes + credentials
├── nodes/Acme/Acme.node.ts
├── credentials/AcmeApi.credentials.ts
└── tsconfig.json         # compile to dist/
```

```json
{
  "name": "n8n-nodes-acme",
  "keywords": ["n8n-community-node-package"],
  "n8n": {
    "n8nNodesApiVersion": 1,
    "nodes": ["dist/nodes/Acme/Acme.node.js"],
    "credentials": ["dist/credentials/AcmeApi.credentials.js"]
  }
}
```

## Programmatic node — the canonical shape

```typescript
import {
  IExecuteFunctions, INodeExecutionData, INodeType, INodeTypeDescription,
  NodeApiError, NodeOperationError,
} from 'n8n-workflow';

export class Acme implements INodeType {
  description: INodeTypeDescription = {
    displayName: 'Acme',
    name: 'acme',
    icon: 'file:acme.svg',
    group: ['transform'],
    version: 1,
    subtitle: '={{ $parameter["operation"] }}',
    description: 'Interact with the Acme API',
    defaults: { name: 'Acme' },
    inputs: ['main'],
    outputs: ['main'],
    credentials: [{ name: 'acmeApi', required: true }],
    properties: [
      {
        displayName: 'Operation', name: 'operation', type: 'options',
        noDataExpression: true,
        options: [
          { name: 'Get Ticket', value: 'getTicket', action: 'Get a ticket' },
          { name: 'Create Ticket', value: 'createTicket', action: 'Create a ticket' },
        ],
        default: 'getTicket',
      },
      {
        displayName: 'Ticket ID', name: 'ticketId', type: 'string', default: '',
        required: true,
        displayOptions: { show: { operation: ['getTicket'] } },  // conditional UI
      },
    ],
  };

  async execute(this: IExecuteFunctions): Promise<INodeExecutionData[][]> {
    const items = this.getInputData();
    const returnData: INodeExecutionData[] = [];

    for (let i = 0; i < items.length; i++) {           // item-wise, always
      try {
        const operation = this.getNodeParameter('operation', i) as string;
        if (operation === 'getTicket') {
          const ticketId = this.getNodeParameter('ticketId', i) as string;
          const response = await this.helpers.httpRequestWithAuthentication.call(
            this, 'acmeApi',
            { method: 'GET', url: `https://api.acme.com/v1/tickets/${ticketId}`, json: true },
          );
          returnData.push({ json: response, pairedItem: { item: i } });  // keep lineage
        }
      } catch (error) {
        if (this.continueOnFail()) {                   // honor the user's error setting
          returnData.push({ json: { error: error.message }, pairedItem: { item: i } });
          continue;
        }
        if (error.httpCode) throw new NodeApiError(this.getNode(), error);      // remote fault
        throw new NodeOperationError(this.getNode(), error, { itemIndex: i });  // config fault
      }
    }
    return [returnData];
  }
}
```

Non-negotiables encoded above: loop items and resolve parameters per index; set `pairedItem`; honor `continueOnFail()`; classify errors (`NodeApiError` = retryable remote fault, `NodeOperationError` = fix-your-config); authenticate via credential helpers — never read secrets from node parameters.

## Credentials

```typescript
import { IAuthenticateGeneric, ICredentialType, INodeProperties } from 'n8n-workflow';

export class AcmeApi implements ICredentialType {
  name = 'acmeApi';
  displayName = 'Acme API';
  properties: INodeProperties[] = [
    { displayName: 'API Key', name: 'apiKey', type: 'string',
      typeOptions: { password: true }, default: '' },
  ];
  authenticate: IAuthenticateGeneric = {
    type: 'generic',
    properties: { headers: { Authorization: '=Bearer {{$credentials.apiKey}}' } },
  };
  test = { request: { baseURL: 'https://api.acme.com/v1', url: '/me' } };  // "Test" button
}
```

Secrets are encrypted at rest with the instance encryption key and never leave the credentials store; declarative-style `authenticate` blocks inject them into requests.

## Declarative style (skip execute entirely)

Set `requestDefaults` on the description and put `routing` on each operation/field:

```typescript
properties: [{
  displayName: 'Operation', name: 'operation', type: 'options',
  options: [{
    name: 'Get Ticket', value: 'getTicket',
    routing: { request: { method: 'GET', url: '=/tickets/{{$parameter.ticketId}}' } },
  }],
  default: 'getTicket',
}]
```

n8n generates the UI, request execution, pagination hooks (`routing.operations`), and error surfacing.

## Triggers, webhooks, polling

- `webhook()` nodes declare `webhooks: [{name: 'default', httpMethod: 'POST', path: 'acme'}]` and implement `webhookMethods.default.checkExists/create/delete` (register the remote webhook on activate, clean up on deactivate) plus `webhook()` to map the request into items.
- `poll()` nodes run on a schedule and must persist a cursor (`this.getWorkflowStaticData('node')`) so each poll only emits *new* events — the classic at-least-once + dedupe pattern.
- `trigger()` nodes hold live connections (queues, sockets); return a close function for teardown.

## Testing & linting

- `pnpm lint` with `eslint-plugin-n8n-nodes-base` enforces node conventions (naming, defaults, alphabetized options).
- Run locally by `pnpm link`ing the package into `~/.n8n/custom/` (or `N8N_CUSTOM_EXTENSIONS`), then restart n8n.
- Unit-test `execute()` by mocking `IExecuteFunctions` (`getInputData`, `getNodeParameter`, `helpers`) — assert emitted items *and* pairedItem mapping, plus both error paths (continueOnFail true/false).
