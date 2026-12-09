// Loaded only in the disposable Workspace checkout by material_allocation.py.
const port = process.env.ERP4US_QUOTE_REGISTRY_PORT;
module.exports = port
  ? {
      '^/v1/workspace/goals$': {
        target: `http://127.0.0.1:${port}`,
        bypass(request, response) {
          if (request.method === 'POST') return;
          if (request.method !== 'HEAD') return false;
          response.writeHead(204, {
            'Cache-Control': 'no-store',
            'X-Erp4us-Workspace-Intent-Contract': 'read-v1',
          });
          response.end();
          // Keep completed responses out of the pinned Vite proxy.
          return request.url;
        },
      },
    }
  : {};
