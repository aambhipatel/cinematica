const path = require('path');
const { randomBytes } = require('crypto');
const dotenv = require('dotenv');

// Share only bridge settings. Each child loads its own application credentials.
module.exports = function agentConfig(root, env = process.env) {
    const read = dir => dotenv.config({
        path: path.join(root, dir, '.env'), processEnv: {}, quiet: true
    }).parsed || {};
    const web = read('.');
    const agentUrl = new URL(env.AGENT_URL || web.AGENT_URL || 'http://127.0.0.1:8001');
    const local = ['127.0.0.1', 'localhost', '[::1]'].includes(agentUrl.hostname);
    const shared = { AGENT_URL: agentUrl.href };
    const token = env.AGENT_TOKEN || web.AGENT_TOKEN;
    if (local) {
        shared.AGENT_TOKEN = token || read('cineagent').AGENT_TOKEN || randomBytes(32).toString('hex');
    } else if (token) {
        shared.AGENT_TOKEN = token;
    }
    // Pass only catalog settings to the Python child, never the entire web .env.
    const catalog = {};
    if (local) {
        const agent = read('cineagent');
        for (const key of ['TMDB_API_KEY', 'OMDB_API_KEY', 'CINE_LIVE']) {
            const value = env[key] || agent[key] || web[key];
            if (value && !value.startsWith('your_')) catalog[key] = value;
        }
    }
    const verbose = local && (env.NODE_ENV || web.NODE_ENV) !== 'production'
        && (env.CINE_TRACE_PROMPTS || web.CINE_TRACE_PROMPTS || '1') === '1';
    const fileTrace = verbose && (env.CINE_TRACE_FILE || web.CINE_TRACE_FILE || '1') === '1';
    return { agentUrl, shared, local, catalog, verbose, fileTrace };
};
