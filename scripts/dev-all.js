const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const agentDir = path.join(root, 'cineagent');
const venvPython = process.platform === 'win32'
    ? path.join(agentDir, '.venv', 'Scripts', 'python.exe')
    : path.join(agentDir, '.venv', 'bin', 'python');
const python = fs.existsSync(venvPython) ? venvPython : (process.platform === 'win32' ? 'python' : 'python3');

const { agentUrl, shared, local, catalog, verbose, fileTrace } = require('./agent-config')(root);
const agentHost = agentUrl.hostname === '[::1]' ? '::1' : agentUrl.hostname;
const agentPort = agentUrl.port || '80';

function prefix(stream, label, target) {
    let buffer = '';
    stream.setEncoding('utf8');
    stream.on('data', chunk => {
        buffer += chunk;
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop();
        for (const line of lines) target.write(`[${label}] ${line}\n`);
    });
    stream.on('end', () => {
        if (buffer) target.write(`[${label}] ${buffer}\n`);
    });
}

const children = [];
let stopping = false;

function start(label, cmd, args, cwd) {
    const env = { ...process.env, ...shared };
    if (label === 'agent') Object.assign(env, catalog);
    const child = spawn(cmd, args, { cwd, env, stdio: ['ignore', 'pipe', 'pipe'] });
    children.push(child);
    prefix(child.stdout, label, process.stdout);
    prefix(child.stderr, label, process.stderr);
    return child;
}

function shutdown(code = 0) {
    if (stopping) return;
    stopping = true;
    for (const child of children) {
        if (child.exitCode === null && !child.killed) {
            child.kill('SIGTERM');
        }
    }
    const timer = setTimeout(() => process.exit(code), 3000);
    timer.unref();
    let remaining = children.filter(c => c.exitCode === null).length;
    if (remaining === 0) process.exit(code);
    for (const child of children) {
        child.once('exit', () => {
            remaining -= 1;
            if (remaining <= 0) process.exit(code);
        });
    }
}

if (local) shared.CINE_LOCAL_LOGIN = '1';
if (local && catalog.CINE_LIVE !== '0' && (catalog.TMDB_API_KEY || catalog.OMDB_API_KEY)) {
    shared.CINE_CATALOG_AVAILABLE = '1';
}
process.on('SIGINT', () => shutdown(0));
process.on('SIGTERM', () => shutdown(0));

const web = start('web', process.execPath, ['--watch', 'app.js'], root);
web.on('error', err => {
    process.stderr.write(`[web] Failed to start: ${err.message}\n`);
    shutdown(1);
});
web.on('exit', code => {
    if (!stopping) shutdown(code ?? 1);
});

if (local) {
    shared.CINE_TRACE = process.env.CINE_TRACE || '1';
    shared.CINE_TRACE_PROMPTS = verbose ? '1' : '0';
    shared.CINE_TRACE_FILE = fileTrace ? '1' : '0';
    shared.CINE_TRACE_COLOR = process.stdout.isTTY && !('NO_COLOR' in process.env) ? '1' : '0';
    if (verbose && shared.CINE_TRACE === '1') {
        process.stdout.write('[agent] Local prompt tracing enabled. Chat content may appear here. Set CINE_TRACE_PROMPTS=0 to hide it.\n');
        if (fileTrace) {
            const dir = process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'CineAgent') : agentDir;
            process.stdout.write(`[agent] Redacted chat log: ${path.join(dir, 'logs', 'debug.log')} (CINE_TRACE_FILE=0 disables saving)\n`);
        }
    }
    shared.PYTHONIOENCODING = 'utf-8';
    const agent = start(
        'agent',
        python,
        ['-m', 'uvicorn', 'cineagent.channels.http:app', '--host', agentHost, '--port', agentPort, '--no-access-log'],
        agentDir
    );
    agent.on('error', err => {
        process.stderr.write(`[agent] Unavailable (${err.message}). Web app will continue without CineAgent.\n`);
    });
    agent.on('exit', code => {
        if (!stopping && code !== 0) {
            process.stderr.write(`[agent] Exited with code ${code}. Web app will continue and show assistant unavailable.\n`);
        }
    });
} else {
    process.stdout.write(`[agent] Using external AGENT_URL=${agentUrl.origin}; not spawning local Python server.\n`);
}
