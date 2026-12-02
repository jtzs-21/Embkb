import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

const source = readFileSync(new URL('../src/utils/kb.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { streamSSE, waitUploadJobs } = await import('data:text/javascript;base64,' + Buffer.from(compiled).toString('base64'));

test('SSE handles fragmented UTF-8, CRLF, EOF, and batches tokens before result', async () => {
  const originalFetch = globalThis.fetch;
  const text = '中'.repeat(80);
  const payload = [...text].map(content => 'data: ' + JSON.stringify({ content }) + '\r\n\r\n').join('')
    + 'data: ' + JSON.stringify({ result: { answer: text } });
  const bytes = new TextEncoder().encode(payload);
  globalThis.fetch = async () => new Response(new ReadableStream({ start(controller) {
    for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
    controller.close();
  } }));
  const tokens = [];
  let result;
  try {
    await new Promise((resolve, reject) => streamSSE('/test', {}, {
      onToken: token => tokens.push(token), onError: reject, onDone: resolve,
      onResult: value => { assert.equal(tokens.join(''), text); result = value; },
    }));
    assert.equal(tokens.join(''), text);
    assert.ok(tokens.length < 80);
    assert.equal(result.answer, text);
  } finally { globalThis.fetch = originalFetch; }
});

test('SSE stops dispatch after an error frame', async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response('data: {"content":"partial"}\n\ndata: {"error":"failed"}\n\ndata: {"content":"late"}\n\n');
  const tokens = [];
  let done = 0;
  try {
    const error = await new Promise(resolve => streamSSE('/test', {}, {
      onToken: token => tokens.push(token), onError: resolve, onDone: () => done++,
    }));
    assert.equal(error, 'failed');
    assert.equal(tokens.join(''), 'partial');
    assert.equal(done, 0);
  } finally { globalThis.fetch = originalFetch; }
});

test('SSE cancellation settles once and ignores a delayed response', async () => {
  const originalFetch = globalThis.fetch;
  let respond;
  globalThis.fetch = () => new Promise(resolve => { respond = resolve; });
  let tokens = 0, done = 0;
  try {
    const stop = streamSSE('/test', {}, { onToken: () => tokens++, onError: assert.fail, onDone: () => done++ });
    stop();
    stop();
    respond(new Response('data: {"content":"late"}\n\n'));
    await new Promise(resolve => setTimeout(resolve, 60));
    assert.equal(tokens, 0);
    assert.equal(done, 1);
  } finally { globalThis.fetch = originalFetch; }
});

test('batch upload polling uses one request for twenty-five jobs', async () => {
  const originalFetch = globalThis.fetch;
  const ids = Array.from({ length: 25 }, (_, i) => i + 1);
  let requests = 0;
  globalThis.fetch = async url => {
    requests++;
    assert.equal(new URL(url, 'http://localhost').searchParams.getAll('ids').length, 25);
    return Response.json({ jobs: ids.map(id => ({ id, status: 'done' })), total: 25 });
  };
  try {
    assert.equal((await waitUploadJobs(ids)).length, 25);
    assert.equal(requests, 1);
  } finally { globalThis.fetch = originalFetch; }
});
