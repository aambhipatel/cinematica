const request = require('supertest');
const express = require('express');
const { createAgentProxy } = require('../agent-proxy');

const client = { post: jest.fn() };
const logger = { info: jest.fn(), warn: jest.fn() };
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
    client.post.mockResolvedValueOnce({ data: { cleared: true } });
    await post('session/clear').set('Cookie', cookie).send({}).expect(200);
    await post().set('Cookie', cookie).send({}).expect(200);
    expect(client.post.mock.calls[2][1].session_id).not.toBe(client.post.mock.calls[0][1].session_id);
});

test('failed clear keeps the original session until deletion is confirmed', async () => {
    const first = await post().send({});
    const cookie = first.headers['set-cookie'][0].split(';')[0];
    client.post.mockRejectedValueOnce({ code: 'ECONNREFUSED' });
    const clear = () => post('session/clear').set('Cookie', cookie).send({});
    expect((await clear().expect(503)).headers['set-cookie']).toBeUndefined();
    expect((await clear().expect(503)).headers['set-cookie']).toBeUndefined();
    client.post.mockResolvedValueOnce({ data: { cleared: true } });
    expect((await clear().expect(200)).headers['set-cookie'][0]).toMatch(/^cineagent=;/);
    expect(client.post.mock.calls[3][1].session_id).toBe(client.post.mock.calls[0][1].session_id);
});

test('main app mounts the protected proxy', async () => {
    const { app: main } = require('../app');
    await request(main).post('/api/agent/chat').send({}).expect(403);
});

test('configures X-Agent-Token on outbound Axios client when AGENT_TOKEN is set (Patch 2)', async () => {
    const axios = require('axios');
    const prev = process.env.AGENT_TOKEN;
    process.env.AGENT_TOKEN = 'test-shared-secret';
    const postSpy = jest.fn().mockResolvedValue({ data: { reply: 'ok' } });
    const createSpy = jest.spyOn(axios, 'create').mockReturnValue({ post: postSpy });
    try {
        const proxyApp = express().use('/api/agent', createAgentProxy({ logger }));
        await request(proxyApp).post('/api/agent/chat').set('Host', 'example.test').set('Origin', 'http://example.test').send({ message: 'hi' }).expect(200);
        expect(createSpy).toHaveBeenCalledWith(expect.objectContaining({
            headers: { 'X-Agent-Token': 'test-shared-secret' }
        }));
    } finally {
        createSpy.mockRestore();
        if (prev === undefined) delete process.env.AGENT_TOKEN;
        else process.env.AGENT_TOKEN = prev;
    }
});

test('binds session cookie to client fingerprint (Patch 3)', async () => {
    const first = await post().set('User-Agent', 'Browser-A').send({ message: 'hi' }).expect(200);
    const cookie = first.headers['set-cookie'][0].split(';')[0];
    const id1 = client.post.mock.calls[0][1].session_id;

    // Same cookie + same UA reuses session
    await post().set('Cookie', cookie).set('User-Agent', 'Browser-A').send({ message: 'again' }).expect(200);
    expect(client.post.mock.calls[1][1].session_id).toBe(id1);

    // Same cookie + different UA mints a new session UUID and logs warning
    const third = await post().set('Cookie', cookie).set('User-Agent', 'Browser-B').send({ message: 'hi' }).expect(200);
    const id2 = client.post.mock.calls[2][1].session_id;
    expect(id2).not.toBe(id1);
    expect(third.headers['set-cookie'][0]).toContain(id2);
    expect(logger.warn).toHaveBeenCalled();
});

test('trust proxy controls req.protocol and Secure cookie flag (Patch 4)', async () => {
    const withProxy = express();
    withProxy.set('trust proxy', 1);
    withProxy.use('/api/agent', createAgentProxy({ client, logger, max: 5, timeout: 100 }));
    const secureRes = await request(withProxy)
        .post('/api/agent/chat')
        .set('Host', 'example.test')
        .set('Origin', 'https://example.test')
        .set('X-Forwarded-Proto', 'https')
        .send({ message: 'hi' })
        .expect(200);
    expect(secureRes.headers['set-cookie'][0]).toMatch(/;\s*Secure/i);

    // Without trust proxy, X-Forwarded-Proto: https is ignored so req.protocol stays 'http'
    // and Origin https://example.test fails closed with 403.
    const noProxy = express();
    noProxy.use('/api/agent', createAgentProxy({ client, logger, max: 5, timeout: 100 }));
    await request(noProxy)
        .post('/api/agent/chat')
        .set('Host', 'example.test')
        .set('Origin', 'https://example.test')
        .set('X-Forwarded-Proto', 'https')
        .send({ message: 'hi' })
        .expect(403);
});

test('proxy returns 504 when upstream hangs past its own timeout (Patch 8)', async () => {
    const hangingClient = {
        post: jest.fn((_path, _body, opts) => new Promise((_resolve, reject) => {
            opts.signal.addEventListener('abort', () => reject({ code: 'ERR_CANCELED' }));
        }))
    };
    const fastApp = express().use('/api/agent', createAgentProxy({ client: hangingClient, logger, max: 5, timeout: 40 }));
    const started = Date.now();
    const res = await request(fastApp).post('/api/agent/chat').set('Host', 'example.test').set('Origin', 'http://example.test').send({ message: 'hi' }).expect(504);
    expect(res.body.error.code).toBe('AGENT_TIMEOUT');
    expect(Date.now() - started).toBeLessThan(1000);
});

test('F4: proxy enriches page_context strictly from cache and ignores client title', async () => {
    const { LRUCache } = require('lru-cache');
    const { detailKey } = require('../search-results');
    const cache = new LRUCache({ max: 10, ttl: 60000 });
    cache.set(detailKey('tt1375666'), {
        Title: 'Inception', Year: '2010', Genre: 'Action, Sci-Fi', Director: 'Christopher Nolan',
        Plot: 'A thief steals corporate secrets through dream-sharing technology.'
    });
    const proxyClient = { post: jest.fn(async () => ({ data: { reply: 'ok', results: [] } })) };
    const ctxApp = express().use('/api/agent', createAgentProxy({ client: proxyClient, logger, cache, max: 10 }));

    await request(ctxApp).post('/api/agent/chat')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({ message: 'something like this', page_context: { imdb_id: 'tt1375666', type: 'movie', title: 'EVIL INJECTED TITLE' } })
        .expect(200);
    const forwarded = proxyClient.post.mock.calls[0][1].page_context;
    expect(forwarded).toMatchObject({ imdb_id: 'tt1375666', type: 'movie', available: true, title: 'Inception', year: 2010 });
    expect(forwarded.title).not.toContain('EVIL');

    // Cache miss forwards available: false
    await request(ctxApp).post('/api/agent/chat')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({ message: 'what is this about?', page_context: { imdb_id: 'tt9999999', type: 'movie' } })
        .expect(200);
    expect(proxyClient.post.mock.calls[1][1].page_context).toEqual({ imdb_id: 'tt9999999', type: 'movie', available: false });

    // /context/clear forwards cleanly
    await request(ctxApp).post('/api/agent/context/clear')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({})
        .expect(200);
    expect(proxyClient.post.mock.calls[2][0]).toBe('/context/clear');
});

test('POST /api/agent/preview returns local poster from cache or top100 with zero upstream calls', async () => {
    const { LRUCache } = require('lru-cache');
    const { searchKey } = require('../aggregation');
    const cache = new LRUCache({ max: 10, ttl: 60000 });
    cache.set(searchKey('Inception'), { Title: 'Inception', Poster: 'https://m.media-amazon.com/images/inception.jpg' });
    const proxyClient = { post: jest.fn() };
    const top100 = [{ title: 'Interstellar', img: 'https://m.media-amazon.com/images/interstellar.jpg' }];
    const previewApp = express().use('/api/agent', createAgentProxy({ client: proxyClient, logger, cache, getTop100: () => top100, max: 10 }));

    const r1 = await request(previewApp).post('/api/agent/preview')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({ message: 'something like Inception' }).expect(200);
    expect(r1.body).toEqual({ title: 'Inception', poster: 'https://m.media-amazon.com/images/inception.jpg' });

    const r2 = await request(previewApp).post('/api/agent/preview')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({ message: 'summarize Interstellar' }).expect(200);
    expect(r2.body).toEqual({ title: 'Interstellar', poster: 'https://m.media-amazon.com/images/interstellar.jpg' });

    const r3 = await request(previewApp).post('/api/agent/preview')
        .set('Host', 'example.test').set('Origin', 'http://example.test')
        .send({ message: '90s thrillers rated above 7' }).expect(200);
    expect(r3.body).toEqual({ title: null, poster: null });

    expect(proxyClient.post).not.toHaveBeenCalled();
});

test('only an opted-in confirmed login survives proxy restart and conversation clearing', async () => {
    client.post.mockResolvedValueOnce({ data: { state: 'pending' } });
    const login = await post('account').send({ action: 'login', remember: true, browser_id: 'fake' });
    const auth = res => res.headers['set-cookie']?.find(c => c.startsWith('cineagent_auth='));
    expect(auth(login)).toMatch(/HttpOnly; SameSite=Strict/);
    expect(auth(login)).not.toContain('Max-Age');
    const cookie = auth(login).split(';')[0];
    const { browser_id: id } = client.post.mock.calls[0][1];
    expect(id).toMatch(/^[a-f0-9]{64}$/);
    expect(cookie).not.toContain(id);
    client.post.mockResolvedValueOnce({ data: { state: 'connected', remembered: true } });
    const status = await post('account').set('Cookie', cookie).send({ action: 'status' });
    expect(auth(status)).toContain('Max-Age=31536000');
    app = express().use('/api/agent', createAgentProxy({ client, logger }));
    const chat = await post().set('Cookie', cookie).send({ message: 'hello' });
    expect(client.post.mock.calls.at(-1)[1].browser_id).toBe(id);
    client.post.mockResolvedValueOnce({ data: { cleared: true } });
    const clear = await post('session/clear').set('Cookie', [cookie, chat.headers['set-cookie'][0].split(';')[0]]).send({});
    expect(auth(clear)).toBeUndefined();
    await post('account').send({ action: 'status', browser_id: id });
    expect(client.post.mock.calls.at(-1)[1].browser_id).toBeUndefined();
    client.post.mockResolvedValueOnce({ data: { state: 'connected' } });
    const temp = await post('account').set('Cookie', cookie).send({ action: 'status' });
    expect(auth(temp)).not.toContain('Max-Age');
    const logout = await post('account').set('Cookie', cookie).send({ action: 'logout' });
    expect(auth(logout)).toMatch(/^cineagent_auth=;/);
    expect(JSON.stringify(logger.info.mock.calls)).not.toContain(cookie);
});
