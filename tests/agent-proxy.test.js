const request = require('supertest');
const express = require('express');
const { createAgentProxy } = require('../agent-proxy');

const client = { post: jest.fn() };
const logger = { info: jest.fn() };
let app;
function post(route = 'chat') {
    return request(app).post('/api/agent/' + route).set('Host', 'example.test').set('Origin', 'http://example.test');
}
beforeEach(() => {
    jest.clearAllMocks();
    client.post.mockResolvedValue({ data: { reply: 'ok' } });
    app = express().use('/api/agent', createAgentProxy({ client, logger, max: 5, timeout: 100 }));
});

test('issues a private session and ignores supplied identities, including forged cookies', async () => {
    const payload = { session_id: 'fake', message: 'private question' };
    const res = await post().set('Cookie', 'cineagent=fake').send(payload).expect(200);
    expect(res.body.reply).toBe('ok');
    const cookie = res.headers['set-cookie'][0];
    expect(cookie).toMatch(/HttpOnly; SameSite=Strict/);
    const id = client.post.mock.calls[0][1].session_id;
    expect(id).not.toBe('fake');
    expect(cookie).toContain(id);
    expect(client.post.mock.calls[0][2].timeout).toBe(100);
    for (const action of ['draft', 'edit', 'approve', 'send']) {
        await post('email/' + action).set('Cookie', cookie.split(';')[0]).send({ session_id: 'fake', draft_id: 'draft' }).expect(200);
        expect(client.post.mock.calls.at(-1)[1].session_id).toBe(id);
    }
    expect(JSON.stringify(logger.info.mock.calls)).not.toContain(payload.message);
});

test.each([['ECONNABORTED', 504], ['ECONNREFUSED', 503]])('safe upstream failure %s', async (code, status) => {
    client.post.mockRejectedValueOnce({ code });
    const res = await post().send({ message: 'hello' }).expect(status);
    expect(res.body.error.message).toBe('Assistant is unavailable right now');
});

test('limits requests per IP across actions', async () => {
    for (let i = 0; i < 5; i++) await post().send({}).expect(200);
    await post('email/send').send({}).expect(429);
    expect(client.post).toHaveBeenCalledTimes(5);
});

test('rejects cross-site, missing origin, oversized requests and mail commands', async () => {
    await post().set('Origin', 'https://evil.test').send({}).expect(403);
    await request(app).post('/api/agent/chat').send({}).expect(403);
    await post().send({ message: 'x'.repeat(11000) }).expect(413);
    await post().send({ message: '/send 123' }).expect(400);
    expect(client.post).not.toHaveBeenCalled();
});

test('clear invalidates the old session even when its cookie is replayed', async () => {
    const first = await post().send({});
    const cookie = first.headers['set-cookie'][0].split(';')[0];
    await post('session/clear').set('Cookie', cookie).send({}).expect(200);
    await post().set('Cookie', cookie).send({}).expect(200);
    expect(client.post.mock.calls[2][1].session_id).not.toBe(client.post.mock.calls[0][1].session_id);
});

test('main app mounts the protected proxy', async () => {
    const { app: main } = require('../app');
    await request(main).post('/api/agent/chat').send({}).expect(403);
});
