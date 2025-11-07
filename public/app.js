(() => {
  const state = {
    token: localStorage.getItem('token') || null,
    username: localStorage.getItem('username') || null,
    userId: null,
    ws: null,
    reconnectTimer: null,
    pingTimer: null,
    items: new Map(),
  };

  const elements = {
    authSection: document.getElementById('auth-section'),
    appSection: document.getElementById('app'),
    authStatus: document.getElementById('auth-status'),
    welcome: document.getElementById('welcome'),
    itemForm: document.getElementById('item-form'),
    itemsList: document.getElementById('items'),
    usersList: document.getElementById('users'),
    logsList: document.getElementById('logs'),
    connectionCount: document.getElementById('connection-count'),
    latency: document.getElementById('latency'),
    monitorTs: document.getElementById('monitor-timestamp'),
    refreshLogs: document.getElementById('refresh-logs'),
  };

  const registerForm = document.getElementById('register-form');
  const loginForm = document.getElementById('login-form');

  function setStatus(message, isError = true) {
    elements.authStatus.textContent = message || '';
    elements.authStatus.style.color = isError ? '#b00' : '#0a0';
  }

  function showApp() {
    elements.authSection.classList.add('hidden');
    elements.appSection.classList.remove('hidden');
    elements.welcome.textContent = `Connecté en tant que ${state.username}`;
  }

  function showAuth() {
    elements.authSection.classList.remove('hidden');
    elements.appSection.classList.add('hidden');
    setStatus('');
    elements.welcome.textContent = '';
  }

  async function callApi(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {}),
        ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}),
      },
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      const err = new Error(payload.error || 'Requête échouée');
      err.status = response.status;
      throw err;
    }
    return response.json();
  }

  function renderItems() {
    elements.itemsList.innerHTML = '';
    const items = Array.from(state.items.values()).sort((a, b) => a.id - b.id);
    for (const item of items) {
      const li = document.createElement('li');
      li.className = 'item';

      const contentDiv = document.createElement('div');
      const author = document.createElement('strong');
      author.textContent = item.username;
      const text = document.createElement('span');
      text.textContent = item.content;
      const meta = document.createElement('small');
      meta.textContent = `#${item.id} · créé ${formatTime(item.created_at)} · modifié ${formatTime(item.updated_at)}`;
      contentDiv.appendChild(author);
      contentDiv.appendChild(text);
      contentDiv.appendChild(document.createElement('br'));
      contentDiv.appendChild(meta);

      li.appendChild(contentDiv);

      if (item.user_id === state.userId) {
        const actions = document.createElement('div');
        actions.className = 'item-actions';
        const editBtn = document.createElement('button');
        editBtn.type = 'button';
        editBtn.textContent = 'Modifier';
        editBtn.addEventListener('click', () => {
          const next = prompt('Nouveau contenu :', item.content);
          if (next && next.trim()) {
            sendMessage({ type: 'update_item', id: item.id, content: next.trim() });
          }
        });
        const deleteBtn = document.createElement('button');
        deleteBtn.type = 'button';
        deleteBtn.textContent = 'Supprimer';
        deleteBtn.addEventListener('click', () => {
          if (confirm('Supprimer cet item ?')) {
            sendMessage({ type: 'delete_item', id: item.id });
          }
        });
        actions.appendChild(editBtn);
        actions.appendChild(deleteBtn);
        li.appendChild(actions);
      }

      elements.itemsList.appendChild(li);
    }
  }

  function formatTime(timestamp) {
    if (!timestamp) return '--';
    const date = new Date(timestamp * 1000);
    return date.toLocaleString();
  }

  function renderUsers(users) {
    elements.usersList.innerHTML = '';
    users.forEach((user) => {
      const li = document.createElement('li');
      const name = document.createElement('strong');
      name.textContent = user.username;
      const info = document.createElement('small');
      info.textContent = `depuis ${formatTime(user.since)} · vu ${formatTime(user.last_seen)}`;
      li.appendChild(name);
      li.appendChild(document.createElement('br'));
      li.appendChild(info);
      elements.usersList.appendChild(li);
    });
  }

  function renderLogs(logs) {
    elements.logsList.innerHTML = '';
    logs.forEach((entry) => {
      const li = document.createElement('li');
      li.className = 'log-entry';
      const when = formatTime(entry.created_at);
      li.textContent = `[${when}] ${entry.message}`;
      elements.logsList.appendChild(li);
    });
  }

  function updateMonitor(monitor) {
    if (!monitor) return;
    elements.connectionCount.textContent = monitor.connections ?? 0;
    elements.monitorTs.textContent = formatTime(monitor.timestamp);
  }

  function sendMessage(payload) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
      console.warn('Socket indisponible', payload);
      return;
    }
    state.ws.send(JSON.stringify(payload));
  }

  function scheduleReconnect() {
    if (state.reconnectTimer) return;
    state.reconnectTimer = window.setTimeout(() => {
      state.reconnectTimer = null;
      connectSocket();
    }, 2000);
  }

  function connectSocket() {
    if (!state.token) return;
    if (state.ws && state.ws.readyState === WebSocket.OPEN) return;
    const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const wsUrl = `${scheme}://${window.location.hostname}:8765/ws?token=${encodeURIComponent(state.token)}`;
    const ws = new WebSocket(wsUrl);
    state.ws = ws;

    ws.addEventListener('open', () => {
      console.log('Socket ouverte');
      if (state.pingTimer) window.clearInterval(state.pingTimer);
      state.pingTimer = window.setInterval(() => {
        sendMessage({ type: 'ping', timestamp: Date.now() });
      }, 8000);
    });

    ws.addEventListener('close', () => {
      console.log('Socket fermée, tentative de reconnexion');
      if (state.pingTimer) {
        window.clearInterval(state.pingTimer);
        state.pingTimer = null;
      }
      scheduleReconnect();
    });

    ws.addEventListener('message', (event) => {
      try {
        const data = JSON.parse(event.data);
        handleSocketMessage(data);
      } catch (err) {
        console.error('Message invalide', err);
      }
    });
  }

  function handleSocketMessage(data) {
    switch (data.type) {
      case 'init':
        state.userId = data.current_user?.user_id || null;
        if (Array.isArray(data.items)) {
          state.items = new Map(data.items.map((item) => [item.id, item]));
          renderItems();
        }
        if (Array.isArray(data.users)) {
          renderUsers(data.users);
        }
        if (Array.isArray(data.logs)) {
          renderLogs(data.logs);
        }
        updateMonitor(data.monitor);
        break;
      case 'item_added':
        if (data.item) {
          state.items.set(data.item.id, data.item);
          renderItems();
        }
        break;
      case 'item_updated':
        if (data.item) {
          state.items.set(data.item.id, data.item);
          renderItems();
        }
        break;
      case 'item_deleted':
        if (typeof data.id === 'number') {
          state.items.delete(data.id);
          renderItems();
        }
        break;
      case 'presence':
        if (Array.isArray(data.users)) {
          renderUsers(data.users);
        }
        updateMonitor(data.monitor);
        break;
      case 'monitor':
        updateMonitor(data.monitor);
        break;
      case 'logs':
        if (Array.isArray(data.logs)) {
          renderLogs(data.logs);
        }
        break;
      case 'pong':
        if (typeof data.timestamp === 'number') {
          const latency = Date.now() - data.timestamp;
          elements.latency.textContent = latency.toString();
        }
        if (typeof data.server_time === 'number') {
          elements.monitorTs.textContent = formatTime(data.server_time);
        }
        break;
      case 'error':
        console.warn('Erreur côté serveur', data.error);
        break;
      default:
        console.log('Message non géré', data);
    }
  }

  async function refreshItemsFromApi() {
    if (!state.token) return;
    try {
      const payload = await callApi('/api/items');
      if (Array.isArray(payload.items)) {
        state.items = new Map(payload.items.map((item) => [item.id, item]));
        renderItems();
      }
    } catch (err) {
      console.error('Impossible de récupérer les items', err);
    }
  }

  async function refreshLogsFromApi() {
    if (!state.token) return;
    try {
      const payload = await callApi('/api/logs');
      if (Array.isArray(payload.logs)) {
        renderLogs(payload.logs);
      }
    } catch (err) {
      console.error('Impossible de récupérer les logs', err);
    }
  }

  registerForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const formData = new FormData(registerForm);
    const username = formData.get('username').toString().trim();
    const password = formData.get('password').toString();
    try {
      const payload = await callApi('/api/register', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      });
      state.token = payload.token;
      state.username = payload.username;
      localStorage.setItem('token', state.token);
      localStorage.setItem('username', state.username);
      setStatus('Compte créé et connecté', false);
      showApp();
      refreshItemsFromApi();
      refreshLogsFromApi();
      connectSocket();
    } catch (err) {
      setStatus(`Inscription impossible (${err.message})`, true);
    }
  });

  loginForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const formData = new FormData(loginForm);
    const username = formData.get('username').toString().trim();
    const password = formData.get('password').toString();
    try {
      const payload = await callApi('/api/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      });
      state.token = payload.token;
      state.username = payload.username;
      localStorage.setItem('token', state.token);
      localStorage.setItem('username', state.username);
      setStatus('Connecté', false);
      showApp();
      refreshItemsFromApi();
      refreshLogsFromApi();
      connectSocket();
    } catch (err) {
      setStatus(`Connexion impossible (${err.message})`, true);
    }
  });

  elements.itemForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const content = new FormData(elements.itemForm).get('content').toString().trim();
    if (!content) return;
    sendMessage({ type: 'add_item', content });
    elements.itemForm.reset();
  });

  elements.refreshLogs.addEventListener('click', () => {
    sendMessage({ type: 'request_logs' });
  });

  window.addEventListener('beforeunload', () => {
    if (state.ws) {
      state.ws.close();
    }
  });

  async function bootstrap() {
    if (state.token && state.username) {
      try {
        showApp();
        await refreshItemsFromApi();
        await refreshLogsFromApi();
        connectSocket();
      } catch (err) {
        console.error('Erreur lors de la reprise de session', err);
        logout();
      }
    } else {
      showAuth();
    }
  }

  function logout() {
    state.token = null;
    state.username = null;
    state.userId = null;
    localStorage.removeItem('token');
    localStorage.removeItem('username');
    if (state.ws) {
      state.ws.close();
      state.ws = null;
    }
    showAuth();
  }

  bootstrap();
})();
