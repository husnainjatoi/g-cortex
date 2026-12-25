import { api } from '../api.js';
import { h, pageHead, put, badge } from '../ui.js';
import { createChat } from '../chat.js';

export async function render(root, { user }) {
  root.append(pageHead('G-Cortex Assistant', 'Ask questions or tell it what to do. Powered by multi-agent routing, controlled tool calling, Agent Skills, MCP, and Ask GIKI RAG.'));
  root.append(
    createChat({ full: true, role: user.role }).el,
    h('div', { class: 'tip-banner', style: 'margin-top:16px' },
      h('span', { class: 'tip-icon', 'aria-hidden': 'true' }, '✦'),
      h('div', { class: 'small' }, 'Anything the assistant does appears immediately in the matching page and in your Activity history (marked “assistant”). If it cannot do something, the portal backend has refused it and the assistant will explain why.')));

  const capCard = h('section', { class: 'card ai-cap-card', style: 'margin-top:18px' },
    h('div', { class: 'ai-cap-head' },
      h('div', null,
        h('h3', { style: 'margin:0' }, 'AI Architecture: Subagents, Tools, Skills, MCP & RAG'),
        h('div', { class: 'small muted' }, 'Live capabilities attached to the authenticated session.')),
      h('span', { class: 'badge info', id: 'ai-model-badge' }, 'Loading…')),
    h('div', { class: 'ai-cap-grid', id: 'ai-cap-grid' }),
    h('div', { class: 'ai-sub-section' },
      h('h4', { style: 'margin:0 0 8px' }, 'Registered Agent Skills (Google ADK SkillToolset)'),
      h('div', { class: 'ai-skills-grid', id: 'ai-skills-grid' })),
    h('div', { class: 'ai-sub-section' },
      h('div', { class: 'ai-mcp-bar' },
        h('div', null,
          h('h4', { style: 'margin:0' }, 'Model Context Protocol (MCP) Live Console'),
          h('div', { class: 'small muted' }, 'JSON-RPC 2.0 Streamable HTTP at POST /api/mcp (also available via stdio: python -m app.mcp)')),
        h('div', { class: 'ai-mcp-actions', id: 'ai-mcp-actions' })),
      h('pre', { class: 'ai-mcp-out', id: 'ai-mcp-out' }, 'Select an MCP method above to invoke POST /api/mcp live.')));
  root.append(capCard);

  const modelBadge = capCard.querySelector('#ai-model-badge');
  const capGrid = capCard.querySelector('#ai-cap-grid');
  const skillsGrid = capCard.querySelector('#ai-skills-grid');
  const mcpActions = capCard.querySelector('#ai-mcp-actions');
  const mcpOut = capCard.querySelector('#ai-mcp-out');

  async function runMcp(label, rpcPayload) {
    mcpOut.textContent = `Calling ${label} (${rpcPayload.method})…`;
    try {
      const resp = await api.post('/api/mcp', rpcPayload);
      mcpOut.textContent = JSON.stringify(resp, null, 2);
    } catch (e) {
      mcpOut.textContent = `Error: ${e.message}`;
    }
  }

  const MCP_DEMOS = [
    ['initialize', { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-03-26', clientInfo: { name: 'g-cortex-ui', version: '2.0' } } }],
    ['tools/list', { jsonrpc: '2.0', id: 2, method: 'tools/list', params: {} }],
    ['resources/list', { jsonrpc: '2.0', id: 3, method: 'resources/list', params: {} }],
    ['Read Menu', { jsonrpc: '2.0', id: 4, method: 'resources/read', params: { uri: 'gcortex://mess/menu' } }],
    ['prompts/list', { jsonrpc: '2.0', id: 5, method: 'prompts/list', params: {} }],
  ];
  put(mcpActions, MCP_DEMOS.map(([lbl, body]) =>
    h('button', { type: 'button', class: 'btn sm', onclick: () => runMcp(lbl, body) }, lbl)));

  try {
    const [st, sk] = await Promise.all([
      api.get('/api/orchestrator/status'),
      api.get('/api/orchestrator/skills'),
    ]);
    modelBadge.textContent = `${st.model} · ${st.orchestrator === 'online' ? 'Online' : 'Offline fallback'}`;
    modelBadge.className = `badge ${st.orchestrator === 'online' ? 'ok' : 'warn'}`;

    const tiles = [
      ['Subagents', `${st.subagents.length} ADK Specialists`, st.subagents.map(s => s.label).join(' · ')],
      ['Tool Calling', `${st.mcp.tools_count} Session-Bound Tools`, 'Zero SQL access · dry-run pre-checks · confirmation gate'],
      ['Agent Skills', `${st.skills.count} SKILL.md Workflows`, 'Loaded via Google ADK SkillToolset per domain'],
      ['MCP Server', `Protocol ${st.mcp.protocol_version}`, `${st.mcp.tools_count} tools · ${st.mcp.resources_count} resources · ${st.mcp.prompts_count} prompts`],
      ['RAG Pipeline', st.rag.name, `${st.rag.embedding_model} · ${st.rag.vector_store}`],
    ];
    put(capGrid, tiles.map(([k, v, sub]) =>
      h('div', { class: 'ai-cap-tile' },
        h('div', { class: 'small muted' }, k),
        h('div', { class: 'ai-cap-val' }, v),
        h('div', { class: 'small muted' }, sub))));

    put(skillsGrid, (sk.skills || []).map(item =>
      h('details', { class: 'ai-skill-item' },
        h('summary', null,
          h('span', { class: 'ai-skill-name' }, item.name),
          badge(item.domain, item.domain === 'courses' ? 'info' : item.domain === 'mess' ? 'warn' : 'ok')),
        h('p', { class: 'small muted', style: 'margin:8px 0 6px' }, item.description),
        h('div', { class: 'small' }, h('b', null, 'Tools: '), (item.allowed_tools || []).join(', ')),
        h('pre', { class: 'ai-skill-md' }, item.instructions || ''))));
  } catch (_) {
    modelBadge.textContent = 'Unavailable';
    modelBadge.className = 'badge mute';
  }
}
