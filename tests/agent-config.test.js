const fs = require('fs');
const path = require('path');
const os = require('os');
const config = require('../scripts/agent-config');

test('launcher shares the configured port and token without merging private credentials', () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-config-'));
    const agent = path.join(root, 'cineagent');
    fs.mkdirSync(agent);
    try {
        fs.writeFileSync(path.join(root, '.env'), 'AGENT_URL=http://localhost:8123\nAGENT_TOKEN=web\nOMDB_API_KEY=private');
        fs.writeFileSync(path.join(agent, '.env'), 'AGENT_TOKEN=python\nOPENAI_API_KEY=private');
        const { agentUrl, shared, catalog } = config(root, {});
        expect(catalog).toEqual({ OMDB_API_KEY: 'private' });
        expect(config(root, {}).verbose).toBe(true);
        expect(config(root, {}).fileTrace).toBe(true);
        expect(config(root, { CINE_TRACE_FILE: '0' }).fileTrace).toBe(false);
        expect(config(root, { NODE_ENV: 'production' }).fileTrace).toBe(false);
        expect(config(root, { CINE_TRACE_PROMPTS: '0' }).fileTrace).toBe(false);
        expect(config(root, { CINE_TRACE_PROMPTS: '0' }).verbose).toBe(false);
        expect(config(root, { NODE_ENV: 'production', CINE_TRACE_PROMPTS: '1' }).verbose).toBe(false);
        expect(config(root, { AGENT_URL: 'https://external.test' }).verbose).toBe(false);
        fs.appendFileSync(path.join(root, '.env'), '\nCINE_TRACE_PROMPTS=0');
        expect(config(root, {}).verbose).toBe(false);
        expect(config(root, { AGENT_URL: 'https://external.test' }).catalog).toEqual({});
        expect(agentUrl.port).toBe('8123');
        expect(shared).toEqual({ AGENT_URL: 'http://localhost:8123/', AGENT_TOKEN: 'web' });
        expect(config(root, { AGENT_TOKEN: 'shell' }).shared.AGENT_TOKEN).toBe('shell');
        fs.unlinkSync(path.join(root, '.env'));
        expect(config(root, {}).shared.AGENT_TOKEN).toBe('python');
        expect(config(root, { AGENT_URL: 'https://external.test' }).shared.AGENT_TOKEN).toBeUndefined();
    } finally {
        fs.rmSync(root, { recursive: true, force: true });
    }
});
