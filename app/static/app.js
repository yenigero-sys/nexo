'use strict';

/* ==========================================================================
   Constantes y estado
   ========================================================================== */

const MONTHS_ES = [
  'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
  'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
];
const WEEKDAYS_ES = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
const REMINDER_OPTIONS = [
  { value: 0, label: 'Al comenzar' },
  { value: 5, label: '5 minutos antes' },
  { value: 15, label: '15 minutos antes' },
  { value: 30, label: '30 minutos antes' },
  { value: 60, label: '1 hora antes' },
  { value: 120, label: '2 horas antes' },
  { value: 1440, label: 'El día anterior' },
];
const BASE_TITLE = 'Nexo · Mensajería y agenda';
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

const ui = {};
const state = {
  me: null,
  users: [],
  conversations: [],
  messages: [],
  notifications: [],
  appointments: [],
  activeConversationId: null,
  currentMonth: startOfMonth(new Date()),
  selectedDate: startOfDay(new Date()),
  todayKey: dateKey(new Date()),
  view: 'chats',
  authMode: 'login',
  authBusy: false,
  authConfig: { demo: null },
  ws: null,
  wsConnected: false,
  wsDisconnected: false,
  wsEverReady: false,
  reconnectAttempts: 0,
  reconnectTimer: null,
  pingTimer: null,
  typing: new Map(),
  typingSentAt: 0,
  knownMessageIds: new Set(),
  messagesLoading: false,
  messagesHasMore: false,
  messagesError: null,
  loadToken: 0,
  readTimer: null,
  composerSending: false,
  unreadNotifications: 0,
  notifOpen: false,
  modalType: null,
  modalReturnFocus: null,
  modalBusy: false,
  newChatSelection: new Set(),
  editingAppointmentId: null,
  pendingDeleteId: null,
  mobile: window.matchMedia('(max-width: 900px)'),
  todayTimer: null,
};

/* ==========================================================================
   Utilidades generales
   ========================================================================== */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
}

function icon(name, className = 'icon') {
  return `<svg class="${className}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
}

function pad2(number) {
  return String(number).padStart(2, '0');
}

function dateKey(date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function parseDateKey(key) {
  const [year, month, day] = key.split('-').map(Number);
  return new Date(year, month - 1, day);
}

function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function startOfMonth(date) {
  return new Date(date.getFullYear(), date.getMonth(), 1);
}

function addDays(date, amount) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + amount);
}

function sameDay(a, b) {
  return dateKey(a) === dateKey(b);
}

function capitalize(text) {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : '';
}

function longDate(date, { weekday = true, year = false } = {}) {
  let text = `${date.getDate()} de ${MONTHS_ES[date.getMonth()]}`;
  if (year) text += ` de ${date.getFullYear()}`;
  if (weekday) text = `${WEEKDAYS_ES[date.getDay()]}, ${text}`;
  return text;
}

function monthTitle(date) {
  return `${MONTHS_ES[date.getMonth()]} ${date.getFullYear()}`;
}

function formatTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function listTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const now = new Date();
  if (sameDay(date, now)) return formatTime(iso);
  if (sameDay(date, addDays(now, -1))) return 'Ayer';
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getDate()}/${date.getMonth() + 1}`;
  }
  return `${date.getDate()}/${date.getMonth() + 1}/${String(date.getFullYear()).slice(-2)}`;
}

function relativeTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const diff = Math.max(0, Date.now() - date.getTime());
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return 'Ahora';
  if (minutes < 60) return `Hace ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `Hace ${hours} h`;
  const days = Math.floor(hours / 24);
  if (days === 1) return 'Ayer';
  if (days < 7) return `Hace ${days} días`;
  return `${date.getDate()}/${date.getMonth() + 1}/${String(date.getFullYear()).slice(-2)}`;
}

function messageDayLabel(iso) {
  const date = new Date(iso);
  const now = new Date();
  if (sameDay(date, now)) return 'Hoy';
  if (sameDay(date, addDays(now, -1))) return 'Ayer';
  return longDate(date, { weekday: false, year: date.getFullYear() !== now.getFullYear() });
}

function toDateInput(iso) {
  const date = new Date(iso);
  return dateKey(date);
}

function toTimeInput(iso) {
  const date = new Date(iso);
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function timeValue(date) {
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

function initials(name) {
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function reminderLabel(minutes) {
  const option = REMINDER_OPTIONS.find((item) => item.value === Number(minutes));
  if (!option) return `${minutes} min antes`;
  if (option.value === 1440) return 'El día anterior';
  return option.label.replace(' minutos antes', ' min antes').replace(' hora antes', ' h antes').replace(' horas antes', ' h antes');
}

function reminderChipLabel(minutes) {
  if (Number(minutes) === 0) return 'Al comenzar';
  return reminderLabel(minutes);
}

function detectTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch (error) {
    return 'UTC';
  }
}

function pluralize(count, singular, plural) {
  return `${count} ${count === 1 ? singular : plural}`;
}

function updateDocumentTitle() {
  if (!state.me) {
    document.title = BASE_TITLE;
    return;
  }
  const chatUnread = state.conversations.reduce((sum, conversation) => sum + (Number(conversation.unread_count) || 0), 0);
  const total = chatUnread + (Number(state.unreadNotifications) || 0);
  document.title = total > 0 ? `(${total}) ${BASE_TITLE}` : BASE_TITLE;
}

/* ==========================================================================
   API
   ========================================================================== */

class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function extractApiError(data, status) {
  if (data && typeof data.detail === 'string') return data.detail;
  if (data && Array.isArray(data.detail)) {
    const messages = data.detail
      .map((item) => String(item?.msg || '').replace(/^Value error, /, ''))
      .filter(Boolean);
    if (messages.length) return messages.join(' ');
  }
  if (status === 413) return 'El contenido es demasiado largo.';
  if (status === 429) return 'Demasiados intentos. Espera un momento e inténtalo otra vez.';
  if (status >= 500) return 'El servidor tuvo un problema. Inténtalo de nuevo en un momento.';
  return 'No se pudo completar la acción.';
}

async function api(path, { method = 'GET', body, authRedirect = true } = {}) {
  const options = { method, credentials: 'same-origin', headers: {} };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    throw new ApiError('No se pudo conectar con el servidor. Revisa tu conexión.', 0);
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = null;
    }
  }

  if (!response.ok) {
    const message = extractApiError(data, response.status);
    if (response.status === 401 && authRedirect && state.me) {
      handleSessionExpired();
    }
    throw new ApiError(message, response.status);
  }
  return data;
}

/* ==========================================================================
   Elementos y eventos iniciales
   ========================================================================== */

function cacheElements() {
  const ids = [
    'boot-screen', 'auth-screen', 'app', 'login-form', 'register-form',
    'login-email', 'login-password', 'register-name', 'register-email',
    'register-password', 'register-confirm', 'auth-error', 'auth-title',
    'auth-subtitle', 'auth-tabs', 'demo-box', 'demo-login', 'login-submit',
    'register-submit', 'rail-avatar', 'logout-btn', 'view-chats', 'view-agenda',
    'chat-list', 'today-card', 'today-card-eyebrow', 'today-card-title',
    'today-card-sub', 'new-chat-btn', 'chat-empty', 'chat-empty-cta',
    'chat-active', 'chat-back', 'chat-head-avatar', 'chat-title', 'chat-subtitle',
    'chat-panel', 'chat-bell-btn', 'agenda-bell-btn', 'connection-banner',
    'messages', 'composer', 'message-input', 'send-btn', 'new-appt-btn',
    'day-add-btn', 'agenda-subtitle', 'calendar-grid', 'cal-title', 'cal-prev',
    'cal-next', 'cal-today', 'day-eyebrow', 'day-title', 'day-count', 'day-list',
    'notif-panel', 'notif-list', 'notif-read-all', 'notif-footer', 'modal-root',
    'toast-root',
  ];
  for (const id of ids) {
    const key = id.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
    ui[key] = document.getElementById(id);
  }
  ui.boot = document.getElementById('boot-screen');
  ui.railButtons = $$('.rail-btn[data-view]');
  ui.authTabs = $$('.auth-tab');
  ui.authCard = $('.auth-card');
}

function bindEvents() {
  ui.loginForm.addEventListener('submit', handleLoginSubmit);
  ui.registerForm.addEventListener('submit', handleRegisterSubmit);
  ui.demoLogin.addEventListener('click', handleDemoLogin);
  ui.authTabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      if (!state.authBusy) setAuthMode(tab.dataset.authMode);
    });
  });
  ui.authScreen.addEventListener('click', (event) => {
    const toggle = event.target.closest('[data-password-target]');
    if (toggle) togglePasswordVisibility(toggle);
  });

  ui.railButtons.forEach((button) => {
    button.addEventListener('click', () => setView(button.dataset.view));
  });
  ui.logoutBtn.addEventListener('click', logout);

  ui.newChatBtn.addEventListener('click', openNewChatModal);
  ui.chatEmptyCta.addEventListener('click', openNewChatModal);
  ui.newApptBtn.addEventListener('click', () => openAppointmentModal());
  ui.dayAddBtn.addEventListener('click', () => openAppointmentModal(null, dateKey(state.selectedDate)));
  ui.todayCard.addEventListener('click', openAgendaToday);

  ui.chatList.addEventListener('click', (event) => {
    const emptyAction = event.target.closest('[data-action="new-chat"]');
    if (emptyAction) {
      openNewChatModal();
      return;
    }
    const item = event.target.closest('[data-conversation-id]');
    if (item) openConversation(Number(item.dataset.conversationId));
  });

  ui.chatBack.addEventListener('click', () => {
    // En móvil, volver a la lista cierra la conversación activa: si llega un
    // mensaje mientras tanto debe contar como no leído.
    if (state.activeConversationId) resetActiveChat();
    else ui.viewChats.classList.remove('chat-open');
    renderConversations();
  });

  ui.chatBellBtn.addEventListener('click', () => toggleNotifPanel());
  ui.agendaBellBtn.addEventListener('click', () => toggleNotifPanel());

  ui.composer.addEventListener('submit', (event) => {
    event.preventDefault();
    sendMessage();
  });
  ui.messageInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendMessage();
    }
  });
  ui.messageInput.addEventListener('input', () => {
    autoResizeComposer();
    const hasText = ui.messageInput.value.trim().length > 0;
    if (hasText && state.activeConversationId && Date.now() - state.typingSentAt > 1800) {
      if (sendSocket({ type: 'typing', conversation_id: state.activeConversationId })) {
        state.typingSentAt = Date.now();
      }
    }
  });

  ui.messages.addEventListener('click', (event) => {
    if (event.target.closest('#load-more-btn')) {
      loadOlderMessages();
      return;
    }
    if (event.target.closest('[data-retry-messages]')) {
      if (state.activeConversationId) openConversation(state.activeConversationId, { force: true });
    }
  });

  ui.calendarGrid.addEventListener('click', (event) => {
    const cell = event.target.closest('[data-date]');
    if (cell) selectAgendaDate(parseDateKey(cell.dataset.date));
  });
  ui.calPrev.addEventListener('click', () => shiftMonth(-1));
  ui.calNext.addEventListener('click', () => shiftMonth(1));
  ui.calToday.addEventListener('click', selectTodayInAgenda);

  ui.dayList.addEventListener('click', (event) => {
    const add = event.target.closest('[data-add-appt]');
    if (add) {
      openAppointmentModal(null, dateKey(state.selectedDate));
      return;
    }
    const edit = event.target.closest('[data-edit-appt]');
    if (edit) {
      const appointment = state.appointments.find((item) => item.id === Number(edit.dataset.editAppt));
      if (appointment) openAppointmentModal(appointment);
      return;
    }
    const remove = event.target.closest('[data-delete-appt]');
    if (remove) {
      const appointment = state.appointments.find((item) => item.id === Number(remove.dataset.deleteAppt));
      if (appointment) openDeleteAppointmentModal(appointment);
    }
  });

  ui.notifList.addEventListener('click', (event) => {
    const item = event.target.closest('[data-notification-id]');
    if (item) openNotification(Number(item.dataset.notificationId));
  });
  ui.notifReadAll.addEventListener('click', markAllNotificationsRead);
  ui.notifFooter.addEventListener('click', (event) => {
    if (event.target.closest('[data-notif-permission]')) enableBrowserNotifications();
  });

  document.addEventListener('click', (event) => {
    if (!state.notifOpen) return;
    if (event.target.closest('#notif-panel') || event.target.closest('.bell-btn')) return;
    closeNotifPanel();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      if (state.modalType) {
        closeModal();
      } else if (state.notifOpen) {
        closeNotifPanel();
      }
      return;
    }
    if (event.key === 'Tab' && state.modalType) trapModalFocus(event);
  });

  ui.modalRoot.addEventListener('click', handleModalClick);
  ui.modalRoot.addEventListener('change', handleModalChange);
  ui.modalRoot.addEventListener('submit', (event) => {
    const form = event.target.closest('#appointment-form');
    if (form) {
      event.preventDefault();
      saveAppointment(form);
    }
  });

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible' || !state.me) return;
    refreshNotifications().catch(() => {});
    const conv = activeConversation();
    if (conv && isViewingConversation(conv.id)) {
      if (conv.unread_count > 0) {
        conv.unread_count = 0;
        renderConversations();
      }
      scheduleMarkRead(60);
    }
  });

  window.addEventListener('online', () => {
    if (state.me && !state.wsConnected) connectWebSocket();
  });
  window.addEventListener('beforeunload', () => disconnectSocket());
  state.mobile.addEventListener?.('change', (event) => {
    if (!event.matches && state.me && !state.activeConversationId && state.conversations.length) {
      openConversation(state.conversations[0].id);
    }
  });
}

/* ==========================================================================
   Acceso
   ========================================================================== */

function showAuthError(message) {
  if (!ui.authError) return;
  ui.authError.textContent = message;
  ui.authError.hidden = false;
}

function clearAuthError() {
  if (!ui.authError) return;
  ui.authError.hidden = true;
  ui.authError.textContent = '';
}

function setAuthMode(mode) {
  state.authMode = mode === 'register' ? 'register' : 'login';
  const isLogin = state.authMode === 'login';
  ui.authTabs.forEach((tab) => {
    const active = tab.dataset.authMode === state.authMode;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  ui.loginForm.hidden = !isLogin;
  ui.registerForm.hidden = isLogin;
  ui.authTitle.textContent = isLogin ? 'Qué bueno verte' : 'Crea tu espacio';
  ui.authSubtitle.textContent = isLogin
    ? 'Entra para seguir tus conversaciones y tu agenda.'
    : 'Mensajes, citas y recordatorios en un solo lugar.';
  updateDemoBox();
  clearAuthError();
}

function updateDemoBox() {
  const show = state.authMode === 'login' && Boolean(state.authConfig.demo);
  ui.demoBox.hidden = !show;
}

function setAuthBusy(busy, activeMode = null) {
  state.authBusy = busy;
  ui.loginSubmit.disabled = busy;
  ui.registerSubmit.disabled = busy;
  ui.demoLogin.disabled = busy;
  ui.loginSubmit.textContent = busy && activeMode === 'login' ? 'Entrando…' : 'Iniciar sesión';
  ui.registerSubmit.textContent = busy && activeMode === 'register' ? 'Creando cuenta…' : 'Crear mi cuenta';
  ui.demoLogin.textContent = busy && activeMode === 'demo' ? 'Entrando…' : 'Probar demo';
}

function togglePasswordVisibility(button) {
  const input = document.getElementById(button.dataset.passwordTarget);
  if (!input) return;
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  button.classList.toggle('revealed', show);
  button.setAttribute('aria-label', show ? 'Ocultar contraseña' : 'Mostrar contraseña');
  input.focus();
}

async function handleLoginSubmit(event) {
  event.preventDefault();
  if (state.authBusy) return;
  const email = ui.loginEmail.value.trim().toLowerCase();
  const password = ui.loginPassword.value;
  if (!EMAIL_RE.test(email)) {
    showAuthError('Ingresa un correo electrónico válido.');
    ui.loginEmail.focus();
    return;
  }
  if (!password) {
    showAuthError('Escribe tu contraseña.');
    ui.loginPassword.focus();
    return;
  }

  clearAuthError();
  setAuthBusy(true, 'login');
  try {
    const data = await api('/api/auth/login', {
      method: 'POST',
      body: { email, password, timezone: detectTimezone() },
      authRedirect: false,
    });
    ui.loginForm.reset();
    await enterApp(data.user);
  } catch (error) {
    showAuthError(error.message || 'No se pudo iniciar sesión.');
  } finally {
    setAuthBusy(false);
  }
}

async function handleRegisterSubmit(event) {
  event.preventDefault();
  if (state.authBusy) return;
  const name = ui.registerName.value.trim();
  const email = ui.registerEmail.value.trim().toLowerCase();
  const password = ui.registerPassword.value;
  const confirm = ui.registerConfirm.value;

  clearAuthError();
  if (name.length < 2) {
    showAuthError('Escribe tu nombre completo (mínimo 2 caracteres).');
    ui.registerName.focus();
    return;
  }
  if (!EMAIL_RE.test(email)) {
    showAuthError('Ingresa un correo electrónico válido.');
    ui.registerEmail.focus();
    return;
  }
  if (password.length < 8) {
    showAuthError('La contraseña debe tener al menos 8 caracteres.');
    ui.registerPassword.focus();
    return;
  }
  if (password !== confirm) {
    showAuthError('Las contraseñas no coinciden.');
    ui.registerConfirm.focus();
    return;
  }

  setAuthBusy(true, 'register');
  try {
    const data = await api('/api/auth/register', {
      method: 'POST',
      body: { name, email, password, timezone: detectTimezone() },
      authRedirect: false,
    });
    ui.registerForm.reset();
    await enterApp(data.user);
  } catch (error) {
    showAuthError(error.message || 'No se pudo crear la cuenta.');
  } finally {
    setAuthBusy(false);
  }
}

async function handleDemoLogin() {
  if (state.authBusy || !state.authConfig.demo) return;
  clearAuthError();
  setAuthBusy(true, 'demo');
  try {
    const data = await api('/api/auth/login', {
      method: 'POST',
      body: {
        email: state.authConfig.demo.email,
        password: state.authConfig.demo.password,
        timezone: detectTimezone(),
      },
      authRedirect: false,
    });
    await enterApp(data.user);
  } catch (error) {
    showAuthError(error.message || 'La cuenta demo no está disponible.');
  } finally {
    setAuthBusy(false);
  }
}

function showAuth(message = null) {
  const previousEmail = state.me?.email || '';
  disconnectSocket();
  closeModal({ restoreFocus: false });
  closeNotifPanel();
  stopTodayTicker();
  state.me = null;
  resetWorkspaceState();
  ui.app.hidden = true;
  ui.authScreen.hidden = false;
  ui.boot.hidden = true;
  ui.loginForm.reset();
  ui.registerForm.reset();
  if (previousEmail) ui.loginEmail.value = previousEmail;
  setAuthMode('login');
  ui.authScreen.scrollTop = 0;
  if (message) showAuthError(message);
  document.title = BASE_TITLE;
}

function handleSessionExpired() {
  if (!state.me) return;
  showAuth('Tu sesión expiró. Inicia sesión de nuevo.');
}

async function logout() {
  if (state.authBusy) return;
  disconnectSocket();
  try {
    await api('/api/auth/logout', { method: 'POST', authRedirect: false });
  } catch (error) {
    // La sesión local se limpia de todos modos.
  }
  showAuth();
}

async function boot() {
  cacheElements();
  bindEvents();

  try {
    const config = await api('/api/auth/config', { authRedirect: false });
    state.authConfig = config || { demo: null };
  } catch (error) {
    state.authConfig = { demo: null };
  }

  let user = null;
  try {
    const data = await api('/api/auth/session', { authRedirect: false });
    user = data.user;
  } catch (error) {
    user = null;
  }

  ui.boot.hidden = true;
  if (user) {
    try {
      await enterApp(user);
    } catch (error) {
      console.error(error);
      showAuth();
    }
  } else {
    showAuth();
  }
}

/* ==========================================================================
   Entrada a la aplicación y carga de datos
   ========================================================================== */

function resetWorkspaceState() {
  clearTimeout(state.readTimer);
  clearTimeout(state.reconnectTimer);
  state.reconnectTimer = null;
  state.users = [];
  state.conversations = [];
  state.messages = [];
  state.notifications = [];
  state.appointments = [];
  state.activeConversationId = null;
  state.currentMonth = startOfMonth(new Date());
  state.selectedDate = startOfDay(new Date());
  state.todayKey = dateKey(new Date());
  state.typing = new Map();
  state.typingSentAt = 0;
  state.knownMessageIds = new Set();
  state.messagesLoading = false;
  state.messagesHasMore = false;
  state.messagesError = null;
  state.messages = [];
  state.loadToken += 1;
  state.composerSending = false;
  state.unreadNotifications = 0;
  state.notifOpen = false;
  state.modalType = null;
  state.newChatSelection = new Set();
  state.editingAppointmentId = null;
  state.pendingDeleteId = null;
  state.modalBusy = false;
  state.wsConnected = false;
  state.wsDisconnected = false;
  state.wsEverReady = false;
  state.reconnectAttempts = 0;
  state.view = 'chats';

  if (ui.chatList) ui.chatList.innerHTML = '';
  if (ui.messages) ui.messages.innerHTML = '';
  if (ui.chatActive) ui.chatActive.hidden = true;
  if (ui.chatEmpty) ui.chatEmpty.hidden = false;
  if (ui.connectionBanner) ui.connectionBanner.hidden = true;
  if (ui.notifPanel) ui.notifPanel.hidden = true;
  if (ui.viewChats) ui.viewChats.classList.remove('chat-open');
  if (ui.messageInput) {
    ui.messageInput.value = '';
    ui.messageInput.style.height = '';
  }
  if (ui.chatHeadAvatar) ui.chatHeadAvatar.innerHTML = '';
  if (ui.chatTitle) ui.chatTitle.textContent = '';
  if (ui.chatSubtitle) {
    ui.chatSubtitle.textContent = '';
    ui.chatSubtitle.classList.remove('typing');
  }
  document.body.classList.remove('modal-open');
}

async function enterApp(user) {
  disconnectSocket();
  closeModal({ restoreFocus: false });
  closeNotifPanel();
  resetWorkspaceState();
  state.me = user;

  ui.boot.hidden = true;
  ui.authScreen.hidden = true;
  ui.app.hidden = false;
  ui.chatActive.hidden = true;
  ui.chatEmpty.hidden = false;
  ui.viewChats.classList.remove('chat-open');

  renderMe();
  updateConnectionUI();
  setView('chats');
  renderConversations();
  renderNotifications();
  renderAgenda();
  updateBellBadges();

  connectWebSocket();

  const timezone = detectTimezone();
  const syncTimezone = timezone && timezone !== state.me.timezone
    ? api('/api/auth/me', { method: 'PATCH', body: { timezone } })
        .then((data) => { if (state.me) state.me = data.user; })
        .catch(() => {})
    : Promise.resolve();

  const results = await Promise.allSettled([
    syncTimezone,
    refreshUsers(),
    refreshConversations({ autoSelect: false }),
    refreshAppointments(),
    refreshNotifications(),
  ]);

  if (state.me && results.some((result) => result.status === 'rejected')) {
    showToast({
      title: 'Algunos datos no se pudieron cargar',
      text: 'Revisa tu conexión y recarga la página si el problema continúa.',
      icon: 'alert',
      variant: 'error',
    });
  }

  if (!state.mobile.matches && state.conversations.length && !state.activeConversationId) {
    openConversation(state.conversations[0].id);
  }
  startTodayTicker();
}

function renderMe() {
  if (!state.me) return;
  ui.railAvatar.innerHTML = avatarMarkup({
    name: state.me.name,
    color: state.me.avatar_color,
    size: 'avatar-sm',
  });
  ui.railAvatar.title = state.me.name;
}

async function refreshUsers() {
  const data = await api('/api/users');
  state.users = data.users || [];
  if (state.modalType === 'new-chat') renderUserPicker();
}

async function refreshConversations({ autoSelect = true } = {}) {
  const data = await api('/api/conversations');
  state.conversations = data.conversations || [];

  if (state.activeConversationId && !findConversation(state.activeConversationId)) {
    resetActiveChat();
  }

  renderConversations();
  if (state.activeConversationId) renderChatHeader();

  if (
    autoSelect &&
    !state.activeConversationId &&
    !state.mobile.matches &&
    state.conversations.length
  ) {
    openConversation(state.conversations[0].id);
  }
}

async function refreshAppointments() {
  const data = await api('/api/appointments');
  state.appointments = data.appointments || [];
  renderAgenda();
}

async function refreshNotifications() {
  const knownBefore = new Set(state.notifications.map((item) => item.id));
  const data = await api('/api/notifications?limit=50');
  const items = data.notifications || [];
  const serverIds = new Set(items.map((item) => item.id));
  const arrivedDuringFetch = state.notifications.filter(
    (item) => !knownBefore.has(item.id) && !serverIds.has(item.id),
  );
  state.notifications = [...arrivedDuringFetch, ...items]
    .sort((a, b) => b.id - a.id)
    .slice(0, 50);
  const localUnread = state.notifications.filter((item) => !item.read_at).length;
  state.unreadNotifications = Math.max(Number(data.unread_count) || 0, localUnread);
  renderNotifications();
  updateBellBadges();
}

/* ==========================================================================
   WebSocket
   ========================================================================== */

function connectWebSocket() {
  if (!state.me) return;
  if (
    state.ws &&
    (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }
  clearTimeout(state.reconnectTimer);
  state.reconnectTimer = null;

  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  let socket;
  try {
    socket = new WebSocket(`${protocol}//${window.location.host}/ws`);
  } catch (error) {
    state.wsDisconnected = true;
    updateConnectionUI();
    scheduleReconnect();
    return;
  }
  state.ws = socket;

  socket.onopen = () => {
    if (state.ws !== socket) return;
    state.wsConnected = true;
    state.wsDisconnected = false;
    state.reconnectAttempts = 0;
    updateConnectionUI();
    startPing();
  };

  socket.onmessage = (event) => {
    if (state.ws !== socket) return;
    let payload;
    try {
      payload = JSON.parse(event.data);
    } catch (error) {
      return;
    }
    handleSocketEvent(payload).catch((error) => console.error('Evento WebSocket:', error));
  };

  socket.onclose = (event) => {
    if (state.ws !== socket) return;
    state.ws = null;
    state.wsConnected = false;
    stopPing();
    if (!state.me) return;
    if (event.code === 4401) {
      handleSessionExpired();
      return;
    }
    state.wsDisconnected = true;
    updateConnectionUI();
    scheduleReconnect();
  };

  socket.onerror = () => {
    try {
      socket.close();
    } catch (error) {
      // El cierre se gestiona en onclose.
    }
  };
}

function disconnectSocket() {
  clearTimeout(state.reconnectTimer);
  state.reconnectTimer = null;
  stopPing();
  if (state.pingTimer) {
    clearInterval(state.pingTimer);
    state.pingTimer = null;
  }
  if (state.ws) {
    const socket = state.ws;
    state.ws = null;
    socket.onopen = null;
    socket.onmessage = null;
    socket.onclose = null;
    socket.onerror = null;
    try {
      socket.close();
    } catch (error) {
      // nada
    }
  }
  state.wsConnected = false;
}

function startPing() {
  stopPing();
  state.pingTimer = setInterval(() => {
    sendSocket({ type: 'ping' });
  }, 25000);
}

function stopPing() {
  if (state.pingTimer) {
    clearInterval(state.pingTimer);
    state.pingTimer = null;
  }
}

function sendSocket(payload) {
  if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return false;
  try {
    state.ws.send(JSON.stringify(payload));
    return true;
  } catch (error) {
    return false;
  }
}

function scheduleReconnect() {
  if (!state.me || state.reconnectTimer) return;
  state.reconnectAttempts = Math.min(state.reconnectAttempts + 1, 10);
  const delay = Math.min(1000 * 2 ** (state.reconnectAttempts - 1), 15000) + Math.floor(Math.random() * 400);
  state.reconnectTimer = setTimeout(() => {
    state.reconnectTimer = null;
    connectWebSocket();
  }, delay);
  updateConnectionUI();
}

function updateConnectionUI() {
  if (!ui.connectionBanner) return;
  ui.connectionBanner.hidden = !(state.me && state.wsDisconnected);
}

async function handleSocketEvent(payload) {
  switch (payload.type) {
    case 'ready':
      await handleSocketReady(payload);
      break;
    case 'presence':
      applyPresence(Number(payload.user_id), Boolean(payload.online));
      break;
    case 'typing':
      handleTypingEvent(payload);
      break;
    case 'message.new':
      ingestMessage(payload.message);
      break;
    case 'conversation.read':
      applyConversationRead(payload);
      break;
    case 'conversation.created':
      refreshConversations().catch(() => {});
      break;
    case 'notification.new':
      receiveNotification(payload.notification);
      break;
    case 'notification.read':
      applyNotificationRead(Number(payload.id), payload.read_at);
      break;
    case 'notifications.read_all':
      applyAllNotificationsRead(payload.read_at);
      break;
    case 'error':
      if (payload.message) {
        showToast({
          title: 'No se pudo completar la acción',
          text: payload.message,
          icon: 'alert',
          variant: 'error',
        });
      }
      break;
    case 'pong':
    default:
      break;
  }
}

async function handleSocketReady(payload) {
  const wasReady = state.wsEverReady;
  state.wsEverReady = true;

  if (Array.isArray(payload.online)) {
    const online = new Set(payload.online.map(Number));
    state.users = state.users.map((user) => ({ ...user, online: online.has(user.id) }));
    state.conversations = state.conversations.map((conversation) => ({
      ...conversation,
      members: conversation.members.map((member) => ({
        ...member,
        online: online.has(member.id),
      })),
    }));
    renderConversations();
    if (state.activeConversationId) renderChatHeader();
    if (state.modalType === 'new-chat') renderUserPicker();
  }

  if (!wasReady || !state.me) return;

  const activeId = state.activeConversationId;
  const results = await Promise.allSettled([
    refreshUsers(),
    refreshConversations({ autoSelect: false }),
    refreshAppointments(),
    refreshNotifications(),
  ]);
  if (state.me && activeId && state.activeConversationId === activeId && findConversation(activeId)) {
    await openConversation(activeId, { force: true, silent: true });
  }
  if (results.some((result) => result.status === 'rejected') && state.me) {
    showToast({
      title: 'La conexión volvió, pero faltan datos',
      text: 'Recarga la página si notas que algo no está actualizado.',
      icon: 'alert',
      variant: 'error',
    });
  }
}

function applyPresence(userId, online) {
  if (!state.me || userId === state.me.id) return;
  let known = false;
  state.users = state.users.map((user) => {
    if (user.id === userId) {
      known = true;
      return { ...user, online };
    }
    return user;
  });
  state.conversations = state.conversations.map((conversation) => ({
    ...conversation,
    members: conversation.members.map((member) => (
      member.id === userId ? { ...member, online } : member
    )),
  }));
  if (known) {
    renderConversations();
    if (state.activeConversationId) renderChatHeader();
  }
  if (state.modalType === 'new-chat') {
    $$(`[data-presence-user="${userId}"]`).forEach((label) => {
      label.classList.toggle('online', online);
      label.textContent = online ? 'En línea' : 'Desconectado';
    });
  }
}

/* ==========================================================================
   Avatares
   ========================================================================== */

function avatarMarkup({ name, color, size = '', online = false }) {
  return `<span class="avatar ${size}" style="background:${esc(color)}">${esc(initials(name))}${online ? '<span class="presence-dot"></span>' : ''}</span>`;
}

function conversationAvatar(conversation, size = '') {
  if (conversation.type === 'group') {
    return `<span class="avatar ${size} avatar-group">${icon('users')}</span>`;
  }
  const peer = conversation.members.find((member) => member.id !== state.me.id);
  return avatarMarkup({
    name: peer?.name || conversation.display_name,
    color: conversation.avatar_color,
    size,
    online: Boolean(peer?.online),
  });
}

function userAvatar(user, size = '') {
  return avatarMarkup({ name: user.name, color: user.avatar_color, size, online: Boolean(user.online) });
}

/* ==========================================================================
   Conversaciones y mensajes
   ========================================================================== */

function findConversation(conversationId) {
  return state.conversations.find((conversation) => conversation.id === Number(conversationId)) || null;
}

function activeConversation() {
  return findConversation(state.activeConversationId);
}

// Una conversación solo se considera "a la vista" si el usuario está en la
// vista de Mensajes, la pestaña está visible y, en móvil, el chat está abierto
// (no basta con que sea la conversación activa en segundo plano).
function isViewingConversation(conversationId) {
  if (state.view !== 'chats' || state.activeConversationId !== Number(conversationId)) return false;
  if (state.mobile.matches && !ui.viewChats.classList.contains('chat-open')) return false;
  return document.visibilityState === 'visible';
}

function conversationPreview(conversation) {
  const message = conversation.last_message;
  if (!message) return 'Empieza la conversación';
  const body = String(message.body || '').replace(/\s+/g, ' ').trim();
  if (message.sender_id === state.me.id) return `Tú: ${body}`;
  if (conversation.type === 'group') {
    const firstName = String(message.sender_name || '').split(/\s+/)[0];
    return `${firstName}: ${body}`;
  }
  return body;
}

function renderConversations() {
  if (!ui.chatList) return;
  if (!state.conversations.length) {
    ui.chatList.innerHTML = `
      <div class="chat-list-empty">
        <span class="chat-list-empty-icon">${icon('chat')}</span>
        <h3>Todo comienza con un hola</h3>
        <p>Aún no tienes conversaciones. Busca a alguien y empieza a hablar.</p>
        <button type="button" class="btn-primary" data-action="new-chat">${icon('user-plus')} Nueva conversación</button>
      </div>`;
    updateDocumentTitle();
    return;
  }

  ui.chatList.innerHTML = state.conversations.map((conversation) => {
    const active = conversation.id === state.activeConversationId;
    const unread = Number(conversation.unread_count) || 0;
    const lastTime = conversation.last_message?.created_at || conversation.created_at;
    return `
      <button type="button" class="conv-item ${active ? 'active' : ''} ${unread ? 'unread' : ''}" data-conversation-id="${conversation.id}" ${active ? 'aria-current="true"' : ''} aria-label="Abrir conversación con ${esc(conversation.display_name)}${unread ? `, ${unread} sin leer` : ''}">
        ${conversationAvatar(conversation)}
        <span class="conv-main">
          <span class="conv-top">
            <strong>${esc(conversation.display_name)}</strong>
            <span class="conv-time">${esc(listTime(lastTime))}</span>
          </span>
          <span class="conv-bottom">
            <span class="conv-preview">${esc(conversationPreview(conversation))}</span>
            ${unread ? `<span class="unread-badge">${unread > 99 ? '99+' : unread}</span>` : ''}
          </span>
        </span>
      </button>`;
  }).join('');
  updateDocumentTitle();
}

function resetActiveChat() {
  state.loadToken += 1;
  clearTimeout(state.readTimer);
  state.activeConversationId = null;
  state.messages = [];
  state.messagesHasMore = false;
  state.messagesError = null;
  state.messagesLoading = false;
  if (ui.chatActive) ui.chatActive.hidden = true;
  if (ui.chatEmpty) ui.chatEmpty.hidden = false;
  if (ui.messages) ui.messages.innerHTML = '';
  if (ui.viewChats) ui.viewChats.classList.remove('chat-open');
  if (ui.chatHeadAvatar) ui.chatHeadAvatar.innerHTML = '';
  if (ui.chatTitle) ui.chatTitle.textContent = '';
  if (ui.chatSubtitle) {
    ui.chatSubtitle.textContent = '';
    ui.chatSubtitle.classList.remove('typing');
  }
}

function renderChatHeader() {
  const conversation = activeConversation();
  if (!conversation) {
    ui.chatTitle.textContent = '';
    ui.chatSubtitle.textContent = '';
    ui.chatHeadAvatar.innerHTML = '';
    ui.chatSubtitle.classList.remove('typing');
    return;
  }

  ui.chatHeadAvatar.innerHTML = conversationAvatar(conversation);
  ui.chatTitle.textContent = conversation.display_name;
  const typing = state.typing.get(conversation.id);
  ui.chatSubtitle.classList.remove('typing');

  if (typing && typing.size) {
    const names = Array.from(typing.values()).map((item) => item.name);
    let label = 'Varias personas están escribiendo…';
    if (names.length === 1) label = `${names[0]} está escribiendo…`;
    else if (names.length === 2) label = `${names[0]} y ${names[1]} están escribiendo…`;
    ui.chatSubtitle.textContent = label;
    ui.chatSubtitle.classList.add('typing');
    return;
  }

  if (conversation.type === 'direct') {
    const peer = conversation.members.find((member) => member.id !== state.me.id);
    const online = Boolean(peer?.online);
    ui.chatSubtitle.innerHTML = `<span class="status-dot ${online ? 'online' : ''}"></span><span>${online ? 'En línea' : 'Desconectado'}</span>`;
  } else {
    const onlineCount = conversation.members.filter((member) => member.online).length;
    ui.chatSubtitle.innerHTML = `<span class="status-dot ${onlineCount ? 'online' : ''}"></span><span>${conversation.members.length} ${conversation.members.length === 1 ? 'miembro' : 'miembros'}${onlineCount ? ` · ${onlineCount} en línea` : ''}</span>`;
  }
}

function applyConversationRead(payload) {
  const conversation = findConversation(payload.conversation_id);
  if (!conversation) return;
  const member = conversation.members.find((item) => item.id === Number(payload.user_id));
  if (member) {
    member.last_read_message_id = Number(payload.last_read_message_id) || 0;
    member.last_read_at = payload.last_read_at || null;
  }
  if (conversation.id === state.activeConversationId) {
    renderMessages({ preserveScroll: true });
  }
  if (Number(payload.user_id) === state.me.id) {
    conversation.unread_count = 0;
    renderConversations();
  }
}

function handleTypingEvent(payload) {
  const conversationId = Number(payload.conversation_id);
  const userId = Number(payload.user_id);
  if (!state.me || !conversationId || !userId || userId === state.me.id) return;
  if (!state.typing.has(conversationId)) state.typing.set(conversationId, new Map());
  const entries = state.typing.get(conversationId);
  const previous = entries.get(userId);
  if (previous) clearTimeout(previous.timer);
  const timer = setTimeout(() => {
    entries.delete(userId);
    if (!entries.size) state.typing.delete(conversationId);
    if (conversationId === state.activeConversationId) renderChatHeader();
  }, 4500);
  entries.set(userId, { name: payload.name || 'Alguien', timer });
  if (conversationId === state.activeConversationId) renderChatHeader();
}

function clearTyping(conversationId, userId) {
  const entries = state.typing.get(conversationId);
  if (!entries) return;
  const item = entries.get(userId);
  if (!item) return;
  clearTimeout(item.timer);
  entries.delete(userId);
  if (!entries.size) state.typing.delete(conversationId);
  if (conversationId === state.activeConversationId) renderChatHeader();
}

function ingestMessage(message) {
  if (!message || !state.me) return;
  const conversationId = Number(message.conversation_id);
  const messageId = Number(message.id);
  const conversation = findConversation(conversationId);
  if (!conversation) {
    refreshConversations({ autoSelect: false }).catch(() => {});
    return;
  }

  if (state.knownMessageIds.has(messageId)) {
    // El servidor puede entregar el mismo mensaje por HTTP y por WebSocket.
    return;
  }
  state.knownMessageIds.add(messageId);
  if (state.knownMessageIds.size > 5000) {
    state.knownMessageIds = new Set(Array.from(state.knownMessageIds).slice(-2500));
  }

  const fromMe = Number(message.sender_id) === state.me.id;
  if (!fromMe) clearTyping(conversationId, Number(message.sender_id));

  if (!conversation.last_message || messageId >= Number(conversation.last_message.id)) {
    conversation.last_message = message;
    conversation.updated_at = message.created_at;
  }
  state.conversations = [
    conversation,
    ...state.conversations.filter((item) => item.id !== conversationId),
  ];

  const isActive = state.activeConversationId === conversationId;
  const viewing = isViewingConversation(conversationId);

  if (!fromMe && !viewing) {
    conversation.unread_count = (Number(conversation.unread_count) || 0) + 1;
  }

  if (isActive) {
    const nearBottom = isNearBottom(ui.messages, 160);
    state.messages.push(message);
    state.messages.sort((a, b) => a.id - b.id);
    if (!state.messagesLoading) {
      state.messagesError = null;
      if (fromMe || nearBottom) renderMessages({ bottom: true });
      else renderMessages({ preserveScroll: true });
    }
    if (!fromMe && viewing) scheduleMarkRead(120);
  }

  renderConversations();
  if (isActive && fromMe) {
    requestAnimationFrame(() => scrollMessagesToBottom());
  }
}

function isMessageReadByOthers(message, conversation) {
  const others = conversation.members.filter((member) => member.id !== state.me.id);
  if (!others.length) return false;
  return others.every((member) => Number(member.last_read_message_id || 0) >= Number(message.id));
}

function messageTemplate(message) {
  const mine = Number(message.sender_id) === state.me.id;
  const conversation = activeConversation();
  const read = mine && conversation ? isMessageReadByOthers(message, conversation) : false;

  if (mine) {
    return `
      <div class="message-row mine" data-message-id="${message.id}">
        <div class="message-stack">
          <div class="bubble mine">
            <span class="bubble-text">${esc(message.body)}</span>
            <span class="bubble-meta">${formatTime(message.created_at)}${checkIconMarkup(read)}</span>
          </div>
        </div>
      </div>`;
  }

  const showAuthor = conversation && conversation.type === 'group';
  return `
    <div class="message-row" data-message-id="${message.id}">
      <span class="avatar avatar-xs" style="background:${esc(message.sender_color)}">${esc(initials(message.sender_name))}</span>
      <div class="message-stack">
        ${showAuthor ? `<span class="message-author">${esc(message.sender_name)}</span>` : ''}
        <div class="bubble theirs">
          <span class="bubble-text">${esc(message.body)}</span>
          <span class="bubble-meta">${formatTime(message.created_at)}</span>
        </div>
      </div>
    </div>`;
}

function checkIconMarkup(read) {
  return `<svg class="icon check-icon ${read ? 'read' : ''}" aria-hidden="true"><use href="#i-${read ? 'check-double' : 'check'}"></use></svg>`;
}

function isNearBottom(element, threshold = 140) {
  if (!element) return true;
  return element.scrollHeight - element.scrollTop - element.clientHeight < threshold;
}

function scrollMessagesToBottom() {
  if (!ui.messages) return;
  ui.messages.scrollTop = ui.messages.scrollHeight;
}

function renderMessages({ bottom = false, preserveScroll = false } = {}) {
  const box = ui.messages;
  if (!box) return;

  if (state.messagesLoading) {
    box.innerHTML = `
      <div class="message-skeleton"><span></span></div>
      <div class="message-skeleton mine"><span></span></div>
      <div class="message-skeleton alt"><span></span></div>
      <div class="message-skeleton mine alt"><span></span></div>`;
    return;
  }

  if (state.messagesError) {
    box.innerHTML = `
      <div class="messages-error">
        ${icon('alert')}
        <p>${esc(state.messagesError)}</p>
        <button type="button" class="btn-secondary" data-retry-messages>Reintentar</button>
      </div>`;
    return;
  }

  if (!state.messages.length) {
    box.innerHTML = `
      <div class="messages-empty">
        <span class="messages-empty-icon">${icon('chat')}</span>
        <h3>Aún no hay mensajes</h3>
        <p>Escribe el primero para romper el hielo. Tu agenda también está a un clic.</p>
      </div>`;
    return;
  }

  const previousHeight = box.scrollHeight;
  const previousTop = box.scrollTop;
  let html = '';
  if (state.messagesHasMore) {
    html += `<button type="button" class="load-more" id="load-more-btn">${icon('chevron-left')} Mensajes anteriores</button>`;
  }
  let lastDay = null;
  for (const message of state.messages) {
    const day = dateKey(new Date(message.created_at));
    if (day !== lastDay) {
      html += `<div class="date-sep"><span>${esc(messageDayLabel(message.created_at))}</span></div>`;
      lastDay = day;
    }
    html += messageTemplate(message);
  }
  box.innerHTML = html;

  if (bottom) {
    requestAnimationFrame(() => scrollMessagesToBottom());
  } else if (preserveScroll) {
    box.scrollTop = previousTop + (box.scrollHeight - previousHeight);
  }
}

async function openConversation(conversationId, { force = false, silent = false } = {}) {
  const id = Number(conversationId);
  const conversation = findConversation(id);
  if (!conversation) return;
  if (state.activeConversationId === id && !force) {
    ui.viewChats.classList.add('chat-open');
    return;
  }

  state.activeConversationId = id;
  state.messages = [];
  state.messagesHasMore = false;
  state.messagesError = null;
  state.messagesLoading = true;
  state.loadToken += 1;
  const token = state.loadToken;
  clearTimeout(state.readTimer);
  conversation.unread_count = 0;

  ui.chatEmpty.hidden = true;
  ui.chatActive.hidden = false;
  ui.viewChats.classList.add('chat-open');
  ui.messageInput.value = '';
  ui.messageInput.style.height = '';
  ui.connectionBanner.hidden = !(state.me && state.wsDisconnected);
  if (!state.mobile.matches) ui.messageInput.focus();

  renderConversations();
  renderChatHeader();
  renderMessages();

  try {
    const data = await api(`/api/conversations/${id}/messages?limit=50`);
    if (state.loadToken !== token || state.activeConversationId !== id) return;

    const merged = new Map();
    for (const message of data.messages) {
      merged.set(message.id, message);
      state.knownMessageIds.add(message.id);
    }
    for (const message of state.messages) merged.set(message.id, message);
    state.messages = Array.from(merged.values()).sort((a, b) => a.id - b.id);
    state.messagesHasMore = Boolean(data.has_more);
    state.messagesLoading = false;
    renderMessages({ bottom: true });

    markConversationRead(id);
    if (!silent && !state.mobile.matches) ui.messageInput.focus();
  } catch (error) {
    if (state.loadToken !== token) return;
    state.messagesLoading = false;
    state.messagesError = error.message || 'No se pudieron cargar los mensajes.';
    renderMessages();
    if (!silent && error.status !== 401) {
      showToast({
        title: 'No se pudo abrir la conversación',
        text: state.messagesError,
        icon: 'alert',
        variant: 'error',
      });
    }
  }
}

async function loadOlderMessages() {
  const firstMessage = state.messages[0];
  if (!firstMessage || !state.messagesHasMore) return;
  const conversationId = state.activeConversationId;
  const token = state.loadToken;
  const button = document.getElementById('load-more-btn');
  if (button) {
    button.disabled = true;
    button.textContent = 'Cargando…';
  }

  try {
    const data = await api(
      `/api/conversations/${conversationId}/messages?limit=50&before_id=${firstMessage.id}`,
    );
    if (token !== state.loadToken || state.activeConversationId !== conversationId) return;

    const merged = new Map();
    for (const message of data.messages) {
      merged.set(message.id, message);
      state.knownMessageIds.add(message.id);
    }
    for (const message of state.messages) merged.set(message.id, message);
    state.messages = Array.from(merged.values()).sort((a, b) => a.id - b.id);
    state.messagesHasMore = Boolean(data.has_more);
    renderMessages({ preserveScroll: true });
  } catch (error) {
    if (token !== state.loadToken) return;
    renderMessages({ preserveScroll: true });
    showToast({
      title: 'No se pudieron cargar los mensajes anteriores',
      text: error.message,
      icon: 'alert',
      variant: 'error',
    });
  }
}

async function sendMessage() {
  const body = ui.messageInput.value.trim();
  const conversationId = state.activeConversationId;
  if (!body || !conversationId || state.composerSending) return;

  state.composerSending = true;
  ui.sendBtn.disabled = true;
  ui.messageInput.value = '';
  autoResizeComposer();

  try {
    const data = await api(`/api/conversations/${conversationId}/messages`, {
      method: 'POST',
      body: { body },
    });
    ingestMessage(data.message);
    if (state.activeConversationId === conversationId) scrollMessagesToBottom();
  } catch (error) {
    if (state.activeConversationId === conversationId && !ui.messageInput.value) {
      ui.messageInput.value = body;
      autoResizeComposer();
      ui.messageInput.focus();
    }
    if (error.status !== 401) {
      showToast({
        title: 'No se pudo enviar el mensaje',
        text: error.message || 'Inténtalo de nuevo.',
        icon: 'alert',
        variant: 'error',
      });
    }
  } finally {
    state.composerSending = false;
    ui.sendBtn.disabled = false;
    if (state.activeConversationId && !state.mobile.matches) ui.messageInput.focus();
  }
}

function autoResizeComposer() {
  const textarea = ui.messageInput;
  if (!textarea) return;
  textarea.style.height = 'auto';
  textarea.style.height = `${Math.min(textarea.scrollHeight, 150)}px`;
}

function scheduleMarkRead(delay = 150) {
  clearTimeout(state.readTimer);
  state.readTimer = setTimeout(() => {
    const conversationId = state.activeConversationId;
    if (conversationId) markConversationRead(conversationId);
  }, delay);
}

async function markConversationRead(conversationId) {
  if (!state.me || !conversationId) return;
  try {
    const response = await api(`/api/conversations/${conversationId}/read`, { method: 'POST' });
    const conversation = findConversation(conversationId);
    if (conversation) {
      conversation.unread_count = 0;
      const me = conversation.members.find((member) => member.id === state.me.id);
      if (me) {
        me.last_read_message_id = Number(response.last_read_message_id) || 0;
        me.last_read_at = response.last_read_at || null;
      }
      if (state.activeConversationId === conversationId) renderConversations();
    }
  } catch (error) {
    if (error.status !== 401) console.warn('No se pudo marcar como leído:', error.message);
  }
}

/* ==========================================================================
   Notificaciones
   ========================================================================== */

function updateBellBadges() {
  const count = Number(state.unreadNotifications) || 0;
  $$('.bell-badge').forEach((badge) => {
    badge.hidden = count === 0;
    badge.textContent = count > 99 ? '99+' : String(count);
  });
  [ui.chatBellBtn, ui.agendaBellBtn].forEach((button) => {
    if (!button) return;
    button.setAttribute('aria-label', count ? `Notificaciones, ${count} sin leer` : 'Notificaciones');
  });
  updateDocumentTitle();
}

function renderNotifications() {
  if (!ui.notifList) return;
  if (!state.notifications.length) {
    ui.notifList.innerHTML = `
      <div class="notif-empty">
        <span class="notif-empty-icon">${icon('bell')}</span>
        <strong>Todo al día</strong>
        <p>Aquí verás los recordatorios de tus citas. Llegan solos, justo a tiempo.</p>
      </div>`;
  } else {
    ui.notifList.innerHTML = state.notifications.map((notification) => {
      const unread = !notification.read_at;
      return `
        <button type="button" class="notif-item ${unread ? 'unread' : ''}" data-notification-id="${notification.id}" aria-label="${esc(notification.title)}: ${esc(notification.body)}">
          <span class="notif-icon">${icon(notification.kind === 'appointment' ? 'calendar' : 'bell')}</span>
          <span class="notif-body">
            <span class="notif-title">${esc(notification.title)}</span>
            <span class="notif-text">${esc(notification.body)}</span>
            <span class="notif-time">${esc(relativeTime(notification.created_at))}</span>
          </span>
          ${unread ? '<span class="notif-unread-dot"></span>' : ''}
        </button>`;
    }).join('');
  }

  ui.notifReadAll.disabled = !state.notifications.some((notification) => !notification.read_at);
  renderNotificationFooter();
  updateBellBadges();
}

function renderNotificationFooter() {
  if (!ui.notifFooter) return;
  if (!('Notification' in window)) {
    ui.notifFooter.innerHTML = `<button type="button" class="notif-permission" disabled>${icon('bell')} Este navegador no admite avisos de escritorio.</button>`;
    return;
  }
  const permission = Notification.permission;
  if (permission === 'granted') {
    ui.notifFooter.innerHTML = `<button type="button" class="notif-permission granted" disabled>${icon('check')} Avisos del navegador activos</button>`;
  } else if (permission === 'denied') {
    ui.notifFooter.innerHTML = `<button type="button" class="notif-permission" disabled>${icon('bell')} Avisos bloqueados en el navegador</button>`;
  } else {
    ui.notifFooter.innerHTML = `<button type="button" class="notif-permission" data-notif-permission>${icon('bell')} Activar avisos del navegador</button>`;
  }
}

async function enableBrowserNotifications() {
  if (!('Notification' in window)) return;
  try {
    const result = await Notification.requestPermission();
    renderNotificationFooter();
    if (result === 'granted') {
      showToast({
        title: 'Avisos activados',
        text: 'Te avisaremos de tus citas aunque no estés mirando esta pestaña.',
        icon: 'bell',
        variant: 'success',
      });
    }
  } catch (error) {
    // Si el navegador no permite solicitarlo, se queda el estado actual.
  }
}

function notifyBrowser(notification) {
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  const focused = document.visibilityState === 'visible' && document.hasFocus();
  if (focused) return;
  try {
    const browserNotification = new Notification(notification.title, {
      body: notification.body,
      icon: '/static/favicon.svg',
      badge: '/static/favicon.svg',
      tag: `nexo-cita-${notification.id}`,
    });
    browserNotification.onclick = () => {
      window.focus();
      browserNotification.close();
      openNotification(notification.id);
    };
  } catch (error) {
    // Algunos navegadores exigen un service worker; se mantiene el aviso interno.
  }
}

function receiveNotification(notification) {
  if (!notification || !notification.id) return;
  if (state.notifications.some((item) => item.id === notification.id)) return;
  state.notifications.unshift(notification);
  state.notifications.sort((a, b) => b.id - a.id);
  state.notifications = state.notifications.slice(0, 50);
  if (!notification.read_at) state.unreadNotifications += 1;
  renderNotifications();

  showToast({
    title: notification.title || 'Recordatorio de cita',
    text: notification.body,
    icon: 'bell',
    duration: 9500,
    actions: [{
      label: 'Ver agenda',
      primary: true,
      onClick: () => openNotification(notification.id),
    }],
  });
  notifyBrowser(notification);
}

function applyNotificationRead(notificationId, readAt) {
  const notification = state.notifications.find((item) => item.id === Number(notificationId));
  if (!notification || notification.read_at) return;
  notification.read_at = readAt || new Date().toISOString();
  state.unreadNotifications = Math.max(0, state.unreadNotifications - 1);
  renderNotifications();
}

async function markNotificationRead(notificationId) {
  const notification = state.notifications.find((item) => item.id === Number(notificationId));
  if (!notification || notification.read_at) return;
  notification.read_at = new Date().toISOString();
  state.unreadNotifications = Math.max(0, state.unreadNotifications - 1);
  renderNotifications();
  try {
    const data = await api(`/api/notifications/${notificationId}/read`, { method: 'POST' });
    notification.read_at = data.notification.read_at;
    state.unreadNotifications = Math.max(0, Number(data.unread_count) || 0);
    renderNotifications();
  } catch (error) {
    if (error.status !== 401) refreshNotifications().catch(() => {});
  }
}

async function markAllNotificationsRead() {
  if (!state.notifications.some((notification) => !notification.read_at)) return;
  const stamp = new Date().toISOString();
  state.notifications.forEach((notification) => {
    if (!notification.read_at) notification.read_at = stamp;
  });
  state.unreadNotifications = 0;
  renderNotifications();
  try {
    const data = await api('/api/notifications/read-all', { method: 'POST' });
    state.unreadNotifications = Math.max(0, Number(data.unread_count) || 0);
    renderNotifications();
  } catch (error) {
    if (error.status !== 401) refreshNotifications().catch(() => {});
  }
}

function applyAllNotificationsRead(readAt) {
  const stamp = readAt || new Date().toISOString();
  state.notifications.forEach((notification) => {
    if (!notification.read_at) notification.read_at = stamp;
  });
  state.unreadNotifications = 0;
  renderNotifications();
}

async function openNotification(notificationId) {
  const notification = state.notifications.find((item) => item.id === Number(notificationId));
  if (!notification) return;
  closeNotifPanel();
  if (!notification.read_at) markNotificationRead(notification.id);

  const appointment = notification.appointment_id
    ? state.appointments.find((item) => item.id === Number(notification.appointment_id))
    : null;
  const startsAt = appointment?.starts_at || notification.appointment_starts_at;
  if (startsAt) {
    const date = startOfDay(new Date(startsAt));
    state.selectedDate = date;
    state.currentMonth = startOfMonth(date);
  }
  setView('agenda');

  if (notification.appointment_id && !appointment) {
    refreshAppointments().catch(() => {});
  }
}

function toggleNotifPanel(force = null) {
  const open = typeof force === 'boolean' ? force : !state.notifOpen;
  state.notifOpen = open;
  ui.notifPanel.hidden = !open;
  [ui.chatBellBtn, ui.agendaBellBtn].forEach((button) => {
    if (button) button.setAttribute('aria-expanded', open ? 'true' : 'false');
  });
  if (open) {
    renderNotifications();
  }
}

function closeNotifPanel() {
  if (!state.notifOpen && ui.notifPanel?.hidden) return;
  state.notifOpen = false;
  if (ui.notifPanel) ui.notifPanel.hidden = true;
  [ui.chatBellBtn, ui.agendaBellBtn].forEach((button) => {
    if (button) button.setAttribute('aria-expanded', 'false');
  });
}

/* ==========================================================================
   Navegación y agenda
   ========================================================================== */

function setView(view) {
  if (!state.me) return;
  state.view = view === 'agenda' ? 'agenda' : 'chats';
  const showingChats = state.view === 'chats';
  ui.viewChats.hidden = !showingChats;
  ui.viewAgenda.hidden = showingChats;
  ui.railButtons.forEach((button) => {
    const active = button.dataset.view === state.view;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  closeNotifPanel();
  if (showingChats) {
    const active = activeConversation();
    if (active && Number(active.unread_count) > 0 && isViewingConversation(active.id)) {
      // Al volver a Mensajes, lo que llegó mientras estaba en Agenda deja de
      // ser no leído porque la conversación abierta ya está a la vista.
      active.unread_count = 0;
      scheduleMarkRead(150);
      if (active.id === state.activeConversationId) renderMessages({ bottom: true });
    }
    renderConversations();
    if (state.activeConversationId) renderChatHeader();
  } else {
    renderAgenda();
  }
}

function appointmentsByDay() {
  const grouped = new Map();
  for (const appointment of state.appointments) {
    const key = dateKey(new Date(appointment.starts_at));
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(appointment);
  }
  for (const list of grouped.values()) {
    list.sort((a, b) => new Date(a.starts_at) - new Date(b.starts_at));
  }
  return grouped;
}

function appointmentsForDay(key) {
  return state.appointments
    .filter((appointment) => dateKey(new Date(appointment.starts_at)) === key)
    .sort((a, b) => new Date(a.starts_at) - new Date(b.starts_at));
}

function renderAgenda() {
  if (!ui.calendarGrid) return;
  ui.agendaSubtitle.textContent = `Hoy es ${longDate(new Date())}.`;
  renderCalendar();
  renderDayPanel();
  renderTodayCard();
}

function renderCalendar() {
  const year = state.currentMonth.getFullYear();
  const month = state.currentMonth.getMonth();
  ui.calTitle.textContent = monthTitle(state.currentMonth);

  const firstOfMonth = new Date(year, month, 1);
  const offset = (firstOfMonth.getDay() + 6) % 7;
  const gridStart = addDays(firstOfMonth, -offset);
  const todayKeyValue = dateKey(new Date());
  const selectedKey = dateKey(state.selectedDate);
  const grouped = appointmentsByDay();
  const cells = [];

  for (let index = 0; index < 42; index += 1) {
    const date = addDays(gridStart, index);
    const key = dateKey(date);
    const appointments = grouped.get(key) || [];
    const outside = date.getMonth() !== month;
    const dots = appointments.slice(0, 3).map((_, dotIndex) => {
      const suffix = dotIndex === 1 ? ' second' : dotIndex === 2 ? ' third' : '';
      return `<span class="cal-dot${suffix}"></span>`;
    }).join('');
    const more = appointments.length > 3
      ? `<span class="cal-dot-more">+${appointments.length - 3}</span>`
      : '';
    const countLabel = appointments.length
      ? `, ${pluralize(appointments.length, 'cita', 'citas')}`
      : '';
    cells.push(`
      <button type="button" class="cal-day ${outside ? 'outside' : ''} ${key === todayKeyValue ? 'today' : ''} ${key === selectedKey ? 'selected' : ''}" data-date="${key}" aria-label="${esc(longDate(date))}${countLabel}" aria-pressed="${key === selectedKey}">
        <span class="cal-day-num">${date.getDate()}</span>
        <span class="cal-dots">${dots}${more}</span>
      </button>`);
  }
  ui.calendarGrid.innerHTML = cells.join('');
}

function appointmentCardTemplate(appointment) {
  const now = Date.now();
  const past = new Date(appointment.ends_at).getTime() < now;
  return `
    <article class="appt-card ${past ? 'past' : ''}">
      <div class="appt-time">
        <strong>${formatTime(appointment.starts_at)}</strong>
        <span>${formatTime(appointment.ends_at)}</span>
      </div>
      <div class="appt-body">
        <div class="appt-title-row">
          <h3>${esc(appointment.title)}</h3>
          <div class="appt-actions">
            <button type="button" class="icon-btn-ghost" data-edit-appt="${appointment.id}" aria-label="Editar ${esc(appointment.title)}" title="Editar">${icon('pencil')}</button>
            <button type="button" class="icon-btn-ghost danger" data-delete-appt="${appointment.id}" aria-label="Eliminar ${esc(appointment.title)}" title="Eliminar">${icon('trash')}</button>
          </div>
        </div>
        ${appointment.location ? `<p class="appt-meta">${icon('pin')}<span>${esc(appointment.location)}</span></p>` : ''}
        ${appointment.description ? `<p class="appt-desc">${esc(appointment.description)}</p>` : ''}
        <div class="appt-chips">
          <span class="chip reminder">${icon('bell')}${esc(reminderChipLabel(appointment.reminder_minutes))}</span>
          ${past ? '<span class="chip muted">Finalizada</span>' : ''}
        </div>
      </div>
    </article>`;
}

function renderDayPanel() {
  const day = state.selectedDate;
  const key = dateKey(day);
  const appointments = appointmentsForDay(key);
  const now = new Date();

  ui.dayEyebrow.textContent = WEEKDAYS_ES[day.getDay()];
  ui.dayTitle.textContent = `${day.getDate()} de ${MONTHS_ES[day.getMonth()]}${day.getFullYear() !== now.getFullYear() ? ` de ${day.getFullYear()}` : ''}`;
  ui.dayCount.textContent = appointments.length
    ? pluralize(appointments.length, 'cita', 'citas')
    : 'Sin citas';

  if (!appointments.length) {
    ui.dayList.innerHTML = `
      <div class="day-empty">
        <span class="day-empty-icon">${icon('calendar')}</span>
        <strong>Un día libre</strong>
        <p>No tienes citas para esta fecha. ¿Quieres agendar algo?</p>
        <button type="button" class="btn-ghost" data-add-appt>${icon('plus')} Agregar cita</button>
      </div>`;
    return;
  }
  ui.dayList.innerHTML = appointments.map(appointmentCardTemplate).join('');
}

function renderTodayCard() {
  if (!ui.todayCard) return;
  const now = new Date();
  const todayKeyValue = dateKey(now);
  const appointments = appointmentsForDay(todayKeyValue);
  const count = appointments.length;

  ui.todayCardEyebrow.textContent = count
    ? `HOY · ${pluralize(count, 'CITA', 'CITAS')}`
    : 'HOY';
  if (!count) {
    ui.todayCardTitle.textContent = 'Hoy no tienes citas';
    ui.todayCardSub.textContent = 'Toca para agendar tu día';
    ui.todayCard.setAttribute('aria-label', 'Ver la agenda de hoy. No hay citas.');
    return;
  }

  const pending = appointments.find((appointment) => new Date(appointment.ends_at).getTime() >= now.getTime());
  if (pending) {
    const ongoing = new Date(pending.starts_at).getTime() <= now.getTime();
    ui.todayCardTitle.textContent = `${formatTime(pending.starts_at)} · ${pending.title}`;
    ui.todayCardSub.textContent = ongoing ? 'En curso ahora' : 'Tu próxima cita';
  } else {
    ui.todayCardTitle.textContent = 'Todo listo por hoy';
    ui.todayCardSub.textContent = 'No quedan citas pendientes';
  }
  ui.todayCard.setAttribute('aria-label', `Ver la agenda de hoy. ${pluralize(count, 'cita', 'citas')}.`);
}

function openAgendaToday() {
  const today = startOfDay(new Date());
  state.selectedDate = today;
  state.currentMonth = startOfMonth(today);
  setView('agenda');
}

function selectAgendaDate(date) {
  state.selectedDate = startOfDay(date);
  state.currentMonth = startOfMonth(date);
  renderCalendar();
  renderDayPanel();
}

function selectTodayInAgenda() {
  const today = startOfDay(new Date());
  state.selectedDate = today;
  state.currentMonth = startOfMonth(today);
  renderCalendar();
  renderDayPanel();
}

function shiftMonth(amount) {
  const base = new Date(state.currentMonth.getFullYear(), state.currentMonth.getMonth() + amount, 1);
  const maxDay = new Date(base.getFullYear(), base.getMonth() + 1, 0).getDate();
  const day = Math.min(state.selectedDate.getDate(), maxDay);
  state.currentMonth = base;
  state.selectedDate = new Date(base.getFullYear(), base.getMonth(), day);
  renderCalendar();
  renderDayPanel();
}

function startTodayTicker() {
  stopTodayTicker();
  state.todayTimer = setInterval(() => {
    if (!state.me) return;
    const currentKey = dateKey(new Date());
    if (currentKey !== state.todayKey) {
      state.todayKey = currentKey;
      renderCalendar();
      renderDayPanel();
    }
    renderTodayCard();
    ui.agendaSubtitle.textContent = `Hoy es ${longDate(new Date())}.`;
  }, 60000);
}

function stopTodayTicker() {
  if (state.todayTimer) {
    clearInterval(state.todayTimer);
    state.todayTimer = null;
  }
}

/* ==========================================================================
   Modales
   ========================================================================== */

function openModal(content, { type, labelId, size = '' } = {}) {
  state.modalReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  state.modalType = type || 'generic';
  const sizeClass = size === 'sm' ? 'modal-sm' : '';
  ui.modalRoot.innerHTML = `
    <div class="modal-overlay" data-modal-overlay>
      <div class="modal-card ${sizeClass}" role="dialog" aria-modal="true" aria-labelledby="${esc(labelId || '')}">
        ${content}
      </div>
    </div>`;
  document.body.classList.add('modal-open');

  requestAnimationFrame(() => {
    const modal = ui.modalRoot.querySelector('.modal-card');
    if (!modal) return;
    const preferred = modal.querySelector('[data-autofocus]')
      || modal.querySelector('input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled])')
      || modal.querySelector('button:not([disabled])');
    if (preferred) preferred.focus();
  });
}

function closeModal({ restoreFocus = true } = {}) {
  if (!state.modalType && !ui.modalRoot?.innerHTML) return;
  const previousType = state.modalType;
  if (previousType === 'new-chat') state.newChatSelection = new Set();
  if (previousType === 'appointment') state.editingAppointmentId = null;
  if (previousType === 'confirm') state.pendingDeleteId = null;
  state.modalType = null;
  state.modalBusy = false;
  if (ui.modalRoot) ui.modalRoot.innerHTML = '';
  document.body.classList.remove('modal-open');
  const returnFocus = state.modalReturnFocus;
  state.modalReturnFocus = null;
  if (restoreFocus && returnFocus && document.body.contains(returnFocus)) {
    returnFocus.focus();
  }
}

function trapModalFocus(event) {
  const modal = ui.modalRoot.querySelector('.modal-card');
  if (!modal) return;
  const focusable = $$('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])', modal)
    .filter((element) => element.offsetParent !== null);
  if (!focusable.length) {
    event.preventDefault();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function showModalError(elementId, message) {
  const box = document.getElementById(elementId);
  if (!box) return;
  box.textContent = message;
  box.hidden = false;
}

function clearModalError(elementId) {
  const box = document.getElementById(elementId);
  if (!box) return;
  box.hidden = true;
  box.textContent = '';
}

async function handleModalClick(event) {
  if (event.target.closest('[data-close-modal]')) {
    closeModal();
    return;
  }
  if (event.target.matches('[data-modal-overlay]')) {
    closeModal();
    return;
  }
  const createButton = event.target.closest('#create-conversation-btn');
  if (createButton) {
    createConversationFromModal();
    return;
  }
  const confirmButton = event.target.closest('#confirm-action-btn');
  if (confirmButton) {
    if (state.pendingDeleteId) deleteAppointment(state.pendingDeleteId, confirmButton);
  }
}

function handleModalChange(event) {
  const checkbox = event.target.closest('input[name="member"]');
  if (!checkbox) return;
  const userId = Number(checkbox.value);
  const label = checkbox.closest('.user-option');
  if (checkbox.checked) state.newChatSelection.add(userId);
  else state.newChatSelection.delete(userId);
  if (label) label.classList.toggle('selected', checkbox.checked);
  updateNewChatModalState();
}

async function openNewChatModal() {
  try {
    await refreshUsers();
  } catch (error) {
    if (!state.users.length) {
      showToast({
        title: 'No se pudieron cargar las personas',
        text: error.message,
        icon: 'alert',
        variant: 'error',
      });
      return;
    }
  }

  state.newChatSelection = new Set();
  openModal(`
    <div class="modal-head">
      <div>
        <p class="eyebrow">Nueva conversación</p>
        <h2 id="new-chat-title">¿Con quién quieres hablar?</h2>
      </div>
      <button type="button" class="icon-btn" data-close-modal aria-label="Cerrar">${icon('x')}</button>
    </div>
    <p class="modal-sub">Elige una persona para abrir un chat directo o varias para crear un grupo.</p>
    <div id="new-chat-error" class="form-error" role="alert" hidden></div>
    <div id="user-picker" class="user-picker" role="group" aria-label="Personas"></div>
    <div id="group-name-wrap" class="field" hidden>
      <label for="group-name-input">Nombre del grupo <span class="optional">(opcional)</span></label>
      <input id="group-name-input" type="text" maxlength="60" placeholder="Ej. Equipo de diseño" autocomplete="off">
    </div>
    <div class="modal-actions modal-actions-split">
      <span class="selection-hint" id="new-chat-hint"></span>
      <div class="modal-action-buttons">
        <button type="button" class="btn-secondary" data-close-modal>Cancelar</button>
        <button type="button" class="btn-primary" id="create-conversation-btn" disabled>Elige una persona</button>
      </div>
    </div>`, { type: 'new-chat', labelId: 'new-chat-title' });

  renderUserPicker();
  updateNewChatModalState();
}

function renderUserPicker() {
  const picker = document.getElementById('user-picker');
  if (!picker) return;
  if (!state.users.length) {
    picker.innerHTML = `
      <div class="picker-empty">
        Aún no hay otras personas registradas. Comparte el enlace de Nexo para que creen su cuenta y puedan escribirte.
      </div>`;
    return;
  }
  picker.innerHTML = state.users.map((user) => {
    const selected = state.newChatSelection.has(user.id);
    return `
      <label class="user-option ${selected ? 'selected' : ''}">
        <input type="checkbox" name="member" value="${user.id}" ${selected ? 'checked' : ''}>
        ${userAvatar(user)}
        <span class="user-option-info">
          <strong>${esc(user.name)}</strong>
          <small>${esc(user.email || '')}</small>
        </span>
        <span class="presence-label ${user.online ? 'online' : ''}" data-presence-user="${user.id}">${user.online ? 'En línea' : 'Desconectado'}</span>
        <span class="checkmark">${icon('check')}</span>
      </label>`;
  }).join('');
}

function updateNewChatModalState() {
  const button = document.getElementById('create-conversation-btn');
  const hint = document.getElementById('new-chat-hint');
  const groupWrap = document.getElementById('group-name-wrap');
  if (!button || !hint) return;

  const count = state.newChatSelection.size;
  if (!state.users.length) hint.textContent = 'No hay otras personas todavía.';
  else if (count === 0) hint.textContent = 'Elige una o varias personas.';
  else if (count === 1) hint.textContent = 'Se abrirá un chat directo.';
  else hint.textContent = `${pluralize(count, 'persona', 'personas')} · se creará un grupo.`;

  if (groupWrap) groupWrap.hidden = count < 2;
  button.disabled = count === 0;
  button.textContent = count === 0 ? 'Elige una persona' : count === 1 ? 'Iniciar chat' : `Crear grupo (${count})`;
}

async function createConversationFromModal() {
  if (state.modalType !== 'new-chat' || state.modalBusy) return;
  const ids = Array.from(state.newChatSelection);
  if (!ids.length) return;

  const payload = { member_ids: ids };
  if (ids.length > 1) {
    const nameInput = document.getElementById('group-name-input');
    const name = nameInput ? nameInput.value.trim() : '';
    if (name) payload.name = name;
  }

  const button = document.getElementById('create-conversation-btn');
  clearModalError('new-chat-error');
  state.modalBusy = true;
  if (button) {
    button.disabled = true;
    button.textContent = 'Creando…';
  }

  try {
    const data = await api('/api/conversations', { method: 'POST', body: payload });
    closeModal();
    setView('chats');
    await refreshConversations({ autoSelect: false });
    await openConversation(data.conversation.id);
  } catch (error) {
    if (state.modalType === 'new-chat') {
      showModalError('new-chat-error', error.message || 'No se pudo crear la conversación.');
      state.modalBusy = false;
      if (button) {
        button.disabled = false;
        updateNewChatModalState();
      }
    }
  }
}

function defaultAppointmentSlot(date) {
  const now = new Date();
  const todayKeyValue = dateKey(now);
  const targetKey = dateKey(date);

  if (targetKey === todayKeyValue) {
    const candidate = new Date(now.getTime() + 30 * 60000);
    candidate.setSeconds(0, 0);
    const remainder = candidate.getMinutes() % 30;
    if (remainder !== 0) candidate.setMinutes(candidate.getMinutes() + (30 - remainder));
    const candidateEnd = new Date(candidate.getTime() + 60 * 60000);
    if (dateKey(candidate) === todayKeyValue && dateKey(candidateEnd) === todayKeyValue) {
      return { date: todayKeyValue, start: timeValue(candidate), end: timeValue(candidateEnd) };
    }
    const tomorrow = addDays(now, 1);
    return { date: dateKey(tomorrow), start: '10:00', end: '11:00' };
  }
  return { date: targetKey, start: '10:00', end: '11:00' };
}

function openAppointmentModal(appointment = null, presetDateKey = null) {
  const editing = Boolean(appointment);
  const slot = editing
    ? {
        date: toDateInput(appointment.starts_at),
        start: toTimeInput(appointment.starts_at),
        end: toTimeInput(appointment.ends_at),
      }
    : defaultAppointmentSlot(presetDateKey ? parseDateKey(presetDateKey) : state.selectedDate);
  const reminder = editing ? Number(appointment.reminder_minutes) : 15;
  const title = editing ? appointment.title : '';
  const description = editing ? appointment.description : '';
  const location = editing ? appointment.location : '';

  state.editingAppointmentId = editing ? appointment.id : null;
  openModal(`
    <div class="modal-head">
      <div>
        <p class="eyebrow">Agenda</p>
        <h2 id="appointment-modal-title">${editing ? 'Editar cita' : 'Nueva cita'}</h2>
      </div>
      <button type="button" class="icon-btn" data-close-modal aria-label="Cerrar">${icon('x')}</button>
    </div>
    <p class="modal-sub">Te avisaremos por aquí y, si lo activas, también con una notificación del navegador.</p>
    <form id="appointment-form" class="appt-form" novalidate>
      <div id="appt-error" class="form-error" role="alert" hidden></div>
      <label class="field" for="appt-title">
        Título
        <input id="appt-title" type="text" maxlength="120" placeholder="Ej. Reunión de equipo" value="${esc(title)}" data-autofocus required>
      </label>
      <div class="form-row">
        <label class="field" for="appt-date">
          Fecha
          <input id="appt-date" type="date" value="${slot.date}" required>
        </label>
        <label class="field" for="appt-reminder">
          Recordatorio
          <select id="appt-reminder">
            ${REMINDER_OPTIONS.map((option) => `<option value="${option.value}" ${option.value === reminder ? 'selected' : ''}>${esc(option.label)}</option>`).join('')}
          </select>
        </label>
      </div>
      <div class="form-row">
        <label class="field" for="appt-start">
          Inicio
          <input id="appt-start" type="time" value="${slot.start}" required>
        </label>
        <label class="field" for="appt-end">
          Fin
          <input id="appt-end" type="time" value="${slot.end}" required>
        </label>
      </div>
      <label class="field" for="appt-location">
        Ubicación <span class="optional">(opcional)</span>
        <input id="appt-location" type="text" maxlength="120" placeholder="Videollamada, oficina…" value="${esc(location)}">
      </label>
      <label class="field" for="appt-description">
        Descripción <span class="optional">(opcional)</span>
        <textarea id="appt-description" rows="3" maxlength="1000" placeholder="Detalles, enlaces o notas para la cita.">${esc(description)}</textarea>
      </label>
      <div class="modal-actions">
        <button type="button" class="btn-secondary" data-close-modal>Cancelar</button>
        <button type="submit" class="btn-primary" id="appt-submit">${editing ? 'Guardar cambios' : 'Crear cita'}</button>
      </div>
    </form>`, { type: 'appointment', labelId: 'appointment-modal-title' });
}

async function saveAppointment(form) {
  if (state.modalBusy) return;
  const title = form.querySelector('#appt-title').value.trim();
  const dateValue = form.querySelector('#appt-date').value;
  const startValue = form.querySelector('#appt-start').value;
  const endValue = form.querySelector('#appt-end').value;
  const reminder = Number(form.querySelector('#appt-reminder').value);
  const location = form.querySelector('#appt-location').value.trim();
  const description = form.querySelector('#appt-description').value.trim();

  clearModalError('appt-error');
  if (!title) {
    showModalError('appt-error', 'Escribe un título para la cita.');
    form.querySelector('#appt-title').focus();
    return;
  }
  if (!dateValue || !startValue || !endValue) {
    showModalError('appt-error', 'Completa la fecha, la hora de inicio y la hora de fin.');
    return;
  }
  const startsAt = new Date(`${dateValue}T${startValue}`);
  const endsAt = new Date(`${dateValue}T${endValue}`);
  if (Number.isNaN(startsAt.getTime()) || Number.isNaN(endsAt.getTime())) {
    showModalError('appt-error', 'La fecha o la hora no son válidas.');
    return;
  }
  if (endsAt <= startsAt) {
    showModalError('appt-error', 'La hora de fin debe ser posterior a la hora de inicio.');
    form.querySelector('#appt-end').focus();
    return;
  }

  const editingId = state.editingAppointmentId;
  const payload = {
    title,
    description,
    location,
    starts_at: startsAt.toISOString(),
    ends_at: endsAt.toISOString(),
    reminder_minutes: reminder,
  };
  const submitButton = form.querySelector('#appt-submit');
  const originalLabel = submitButton.textContent;
  state.modalBusy = true;
  submitButton.disabled = true;
  submitButton.textContent = 'Guardando…';

  try {
    let saved;
    if (editingId) {
      const data = await api(`/api/appointments/${editingId}`, { method: 'PATCH', body: payload });
      saved = data.appointment;
    } else {
      const data = await api('/api/appointments', { method: 'POST', body: payload });
      saved = data.appointment;
    }
    const savedDate = startOfDay(new Date(saved.starts_at));
    closeModal();
    state.selectedDate = savedDate;
    state.currentMonth = startOfMonth(savedDate);
    await refreshAppointments();
    setView('agenda');
    showToast({
      title: editingId ? 'Cita actualizada' : 'Cita creada',
      text: `${formatTime(saved.starts_at)} · ${saved.title}`,
      icon: 'calendar',
      variant: 'success',
      duration: 5000,
    });
  } catch (error) {
    if (state.modalType === 'appointment') {
      showModalError('appt-error', error.message || 'No se pudo guardar la cita.');
      state.modalBusy = false;
      if (document.body.contains(submitButton)) {
        submitButton.disabled = false;
        submitButton.textContent = originalLabel;
      }
    }
  }
}

function openDeleteAppointmentModal(appointment) {
  state.pendingDeleteId = appointment.id;
  openModal(`
    <div class="confirm-art">${icon('trash')}</div>
    <h2 id="confirm-title">¿Eliminar esta cita?</h2>
    <p class="modal-sub">Se quitará «${esc(appointment.title)}» de tu agenda. Esta acción no se puede deshacer.</p>
    <div class="modal-actions">
      <button type="button" class="btn-secondary" data-close-modal>Cancelar</button>
      <button type="button" class="btn-danger" id="confirm-action-btn">Eliminar cita</button>
    </div>`, { type: 'confirm', labelId: 'confirm-title', size: 'sm' });
}

async function deleteAppointment(appointmentId, button) {
  if (state.modalBusy) return;
  state.modalBusy = true;
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'Eliminando…';
  try {
    await api(`/api/appointments/${appointmentId}`, { method: 'DELETE' });
    closeModal();
    await Promise.allSettled([refreshAppointments(), refreshNotifications()]);
    showToast({
      title: 'Cita eliminada',
      text: 'La cita se quitó de tu agenda.',
      icon: 'trash',
      variant: 'success',
      duration: 4500,
    });
  } catch (error) {
    showToast({
      title: 'No se pudo eliminar la cita',
      text: error.message,
      icon: 'alert',
      variant: 'error',
    });
    if (document.body.contains(button)) {
      button.disabled = false;
      button.textContent = original;
      state.modalBusy = false;
    }
  }
}

/* ==========================================================================
   Toasts
   ========================================================================== */

function showToast({
  title,
  text = '',
  icon: iconName = 'bell',
  variant = 'info',
  actions = [],
  duration = 8000,
}) {
  if (!ui.toastRoot) return;
  const toast = document.createElement('div');
  toast.className = `toast ${variant || 'info'}`;
  toast.innerHTML = `
    <span class="toast-icon">${icon(iconName)}</span>
    <div class="toast-content">
      <p class="toast-title">${esc(title)}</p>
      ${text ? `<p class="toast-text">${esc(text)}</p>` : ''}
    </div>
    <button type="button" class="toast-close" aria-label="Cerrar aviso">${icon('x')}</button>`;

  let timer = null;
  const dismiss = () => {
    if (toast.classList.contains('leaving')) return;
    toast.classList.add('leaving');
    if (timer) clearTimeout(timer);
    setTimeout(() => toast.remove(), 220);
  };

  toast.querySelector('.toast-close').addEventListener('click', dismiss);
  if (actions.length) {
    const actionsWrap = document.createElement('div');
    actionsWrap.className = 'toast-actions';
    for (const action of actions) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `toast-btn ${action.primary ? 'primary' : ''}`;
      button.textContent = action.label;
      button.addEventListener('click', () => {
        dismiss();
        if (typeof action.onClick === 'function') action.onClick();
      });
      actionsWrap.appendChild(button);
    }
    toast.querySelector('.toast-content').appendChild(actionsWrap);
  }

  ui.toastRoot.appendChild(toast);
  while (ui.toastRoot.children.length > 4) {
    ui.toastRoot.firstElementChild.remove();
  }
  timer = setTimeout(dismiss, duration);
}

/* ==========================================================================
   Arranque
   ========================================================================== */

document.addEventListener('DOMContentLoaded', boot);
