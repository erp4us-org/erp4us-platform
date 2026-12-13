// Adapted from the reviewed UI HTTPS fixture's private loopback bridges.
import assert from 'node:assert/strict';
import { appendFileSync, existsSync } from 'node:fs';
import { createServer } from 'node:http';
import { createConnection, createServer as tcpServer } from 'node:net';

function bridge(host, port, target, targetPort) {
  tcpServer((client) => {
    const upstream = createConnection({ host: target, port: targetPort });
    client.on('error', () => upstream.destroy());
    upstream.on('error', () => client.destroy());
    client.pipe(upstream).pipe(client);
  }).listen(port, host);
}

bridge('127.0.0.1', 8080, 'master-data', 8080);
bridge('0.0.0.0', 8096, '127.0.0.1', 8095);
const routing = process.argv.includes('--routing');
if (routing) bridge('127.0.0.1', 8093, 'inventory', 8093);

createServer(async (request, response) => {
  try {
    assert.equal(request.method, 'POST');
    assert.equal(request.url, '/v1/chat/completions');
    assert.equal(request.headers.authorization, undefined);
    assert(
      !Object.keys(request.headers).some((name) =>
        name.startsWith('x-erp4us-'),
      ),
    );
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    const body = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    assert(
      (routing ? ['local-assistant', 'local-reasoning'] : ['novamotion-mock'])
        .includes(body.model),
    );
    const input = body.messages.at(-1).content;
    let decision;
    let call;
    if (input === 'Registry synthetic connection test. Return {"ok":true}.') {
      decision = { ok: true };
      call = routing ? `probe:${body.model}` : 'probe';
    } else {
      const { question, tool_results: results } = JSON.parse(input);
      assert.equal(question, 'Which parts mention Servo motor?');
      if (!results.length) {
        decision = {
          action: 'call_tool',
          tool: 'article_search',
          arguments: { query: 'NM-MOTOR' },
        };
        call = 'proposal';
      } else {
        const [match] = results[0].data.matches;
        assert.equal(match.sku, 'NM-MOTOR');
        assert.equal(match.name, 'Servo motor');
        for (const field of ['tenant_id', 'organization_id', 'created_by']) {
          assert(!(field in match));
        }
        decision = {
          action: 'final',
          answer: `${match.sku} is ${match.name}.`,
          evidence: [1],
        };
        call = 'answer';
      }
    }
    if (existsSync('/tmp/mock-off')) {
      appendFileSync('/tmp/model-calls', 'unavailable\n');
      response.writeHead(503).end();
      return;
    }
    appendFileSync('/tmp/model-calls', `${call}\n`);
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.end(
      JSON.stringify({
        choices: [
          {
            message: { role: 'assistant', content: JSON.stringify(decision) },
            finish_reason: 'stop',
          },
        ],
      }),
    );
  } catch {
    appendFileSync('/tmp/model-calls', 'unexpected\n');
    response.writeHead(400).end();
  }
}).listen(8081, '127.0.0.1');
