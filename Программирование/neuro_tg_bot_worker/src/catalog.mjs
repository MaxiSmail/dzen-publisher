/**
 * Lead magnet packs and deep-link payload registry for @neuro_tech2026.
 * Synchronized with Программирование/neuro_prompts_catalog/catalog.json.
 */

export const DEFAULT_CATALOG_BASE_URL = "https://github.com/MaxiSmail/neuro-prompts-catalog";
export const DEFAULT_PACK_ID = "prompts2026";

/**
 * Registry of lead-magnet packs.
 * Keys map directly to Telegram /start <pack_id> payloads and callback data.
 */
export const PACKS = {
  prompts2026: {
    id: "prompts2026",
    title: "Базовый комплект «НейроСети 2026» (4 пака + быстрый старт)",
    shortLabel: "Весь комплект 2026",
    category: "bundle",
    filePath: "README.md",
    attachmentName: "neuro-tech2026-quickstart.md",
    summary:
      "Сводная шпаргалка по всем 4 направлениям: ИИ-агенты, разработка, бизнес-аналитика и редакция контента.",
    highlights: [
      "Системный каркас промпта (Роль -> Контекст -> Ограничения -> Формат выхода)",
      "4 готовых рабочих сценария на каждый день из публичного каталога",
      "Прямая навигация по тематическим пакам в боте и на GitHub",
    ],
    quickPrompt:
      "Роль: инженер-практик по ИИ и автоматизации. Задача: разбей процесс [ОПИСАНИЕ] на 4 шага, укажи где нужен детерминированный скрипт (Python/SQL/n8n), а где LLM-вызов, и сформируй JSON-схему результата без лишних пояснений.",
  },
  automation_agents: {
    id: "automation_agents",
    title: "Пак 01: ИИ-агенты и автоматизация (n8n, API, Python)",
    shortLabel: "01. Агенты и автоматизация",
    category: "automation",
    filePath: "packs/01-automation-agents.md",
    attachmentName: "01-automation-agents.md",
    summary:
      "Промпты и архитектурные шаблоны для проектирования пайплайнов: маршрутизация запросов, строгий JSON, retry-логика и разбор логов.",
    highlights: [
      "Архитектор n8n/Python-воркфлоу с оценкой точек отказа",
      "Строгий экстрактор данных в JSON-схему без галлюцинаций",
      "Диагностика сбоев webhook/API и план фоллбэка",
    ],
    quickPrompt:
      "Спроектируй пайплайн автоматизации для задачи [ЗАДАЧА]: входные данные, валидация схемы, 2 уровня фоллбэка при 429/5xx ошибках и формат уведомления об инциденте.",
  },
  coding_pack: {
    id: "coding_pack",
    title: "Пак 02: Разработка, архитектура и код-ревью",
    shortLabel: "02. Код и архитектура",
    category: "engineering",
    filePath: "packs/02-coding-architecture.md",
    attachmentName: "02-coding-architecture.md",
    summary:
      "Шаблоны для проектирования модулей, поиска багов, генерации edge-case тестов и безопасного рефакторинга.",
    highlights: [
      "Аудит кода на гонки, утечки состояния и скрытые ошибки",
      "Генератор модульных тестов под pytest / node --test",
      "План поэтапного рефакторинга без поломки контрактов",
    ],
    quickPrompt:
      "Проведи технический аудит этого фрагмента кода: выдели 1) критические баги и edge-cases, 2) нарушения контрактов и утечки ресурсов, 3) минимальный патч с сохранением обратной совместимости.",
  },
  business_pack: {
    id: "business_pack",
    title: "Пак 03: Бизнес-аналитика, КП и процессы",
    shortLabel: "03. Бизнес и аналитика",
    category: "business",
    filePath: "packs/03-business-analytics.md",
    attachmentName: "03-business-analytics.md",
    summary:
      "Прикладные промпты для коммерческих предложений, разбора таблиц метрик, аудита узких мест и ТЗ подрядчикам.",
    highlights: [
      "Коммерческое предложение под конкретную боль клиента без воды",
      "Разбор KPI/воронки и поиск точек потери конверсии",
      "Превращение хаотичных заметок созвона в чёткое ТЗ со сроками",
    ],
    quickPrompt:
      "На основе тезисов созвона [ТЕКСТ] собери структуру КП: 1) задача клиента в цифрах, 2) архитектура решения в 3 этапах, 3) измеримые критерии приёмки, 4) риски и допущения.",
  },
  content_pack: {
    id: "content_pack",
    title: "Пак 04: Экспертная редакция и фактчекинг",
    shortLabel: "04. Контент и редакция",
    category: "editorial",
    filePath: "packs/04-content-editorial.md",
    attachmentName: "04-content-editorial.md",
    summary:
      "Промпты для превращения сырых заметок и исследований в плотные экспертные разборы без штампов и выдуманных цифр.",
    highlights: [
      "Критик-фактчекер: проверка утверждений и отсев клише",
      "Адаптация технического лонгрида под Telegram, VK и Хабр/VC",
      "Выжимка практических выводов из документации и релизов",
    ],
    quickPrompt:
      "Проверь черновик на штампы и неподтверждённые заявления: замени общие фразы на конкретные шаги, выдели тезисы, требующие ссылки на источник, и сократи воду на 30%.",
  },
};

/**
 * Resolve a deep-link payload or pack ID safely.
 *
 * @param {string|undefined|null} rawPayload
 * @returns {{pack: typeof PACKS[keyof typeof PACKS], matchedExact: boolean}}
 */
export function resolvePack(rawPayload) {
  const normalized = String(rawPayload ?? "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, "");

  if (!normalized) {
    return { pack: PACKS[DEFAULT_PACK_ID], matchedExact: true };
  }

  if (Object.hasOwn(PACKS, normalized)) {
    return { pack: PACKS[normalized], matchedExact: true };
  }

  const aliases = {
    start: "prompts2026",
    all: "prompts2026",
    bundle: "prompts2026",
    agents: "automation_agents",
    automation: "automation_agents",
    n8n: "automation_agents",
    code: "coding_pack",
    coding: "coding_pack",
    dev: "coding_pack",
    business: "business_pack",
    analytics: "business_pack",
    content: "content_pack",
    editorial: "content_pack",
  };

  if (Object.hasOwn(aliases, normalized)) {
    return { pack: PACKS[aliases[normalized]], matchedExact: true };
  }

  return { pack: PACKS[DEFAULT_PACK_ID], matchedExact: false };
}

/**
 * Escape HTML special characters for Telegram HTML parse_mode.
 *
 * @param {string} value
 * @returns {string}
 */
export function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

/**
 * Build GitHub URL for a pack or repository root.
 *
 * @param {typeof PACKS[keyof typeof PACKS]} pack
 * @param {string} [catalogBaseUrl]
 * @returns {string}
 */
export function buildPackUrl(pack, catalogBaseUrl = DEFAULT_CATALOG_BASE_URL) {
  const base = String(catalogBaseUrl || DEFAULT_CATALOG_BASE_URL).replace(/\/+$/, "");
  if (!pack.filePath || pack.filePath === "README.md") {
    return base;
  }
  return `${base}/blob/main/${pack.filePath}`;
}

/**
 * Build structured Telegram HTML message for delivering a verified pack.
 *
 * @param {typeof PACKS[keyof typeof PACKS]} pack
 * @param {{catalogBaseUrl?: string, unknownPayloadNote?: boolean}} [opts]
 * @returns {string}
 */
export function formatPackDeliveryMessage(pack, opts = {}) {
  const packUrl = buildPackUrl(pack, opts.catalogBaseUrl);
  const catalogRoot = String(opts.catalogBaseUrl || DEFAULT_CATALOG_BASE_URL).replace(/\/+$/, "");
  const bullets = pack.highlights.map((item) => `• ${escapeHtml(item)}`).join("\n");

  const prefix = opts.unknownPayloadNote
    ? "<i>Запрошенный идентификатор не найден — открыт базовый комплект «НейроСети 2026».</i>\n\n"
    : "";

  return (
    `${prefix}` +
    `✅ <b>Подписка подтверждена — материалы открыты</b>\n\n` +
    `📦 <b>${escapeHtml(pack.title)}</b>\n` +
    `${escapeHtml(pack.summary)}\n\n` +
    `<b>Что внутри:</b>\n${bullets}\n\n` +
    `<b>Быстрый шаблон для запуска:</b>\n` +
    `<code>${escapeHtml(pack.quickPrompt)}</code>\n\n` +
    `🔗 <a href="${escapeHtml(packUrl)}">Открыть полную версию на GitHub</a>\n` +
    `📚 <a href="${escapeHtml(catalogRoot)}">Весь каталог промптов MaxiSmail</a>`
  );
}

/**
 * Build downloadable Markdown cheat-sheet attached via sendDocument.
 *
 * @param {typeof PACKS[keyof typeof PACKS]} pack
 * @param {string} [catalogBaseUrl]
 * @returns {string}
 */
export function buildPackMarkdownDocument(pack, catalogBaseUrl = DEFAULT_CATALOG_BASE_URL) {
  const packUrl = buildPackUrl(pack, catalogBaseUrl);
  const catalogRoot = String(catalogBaseUrl || DEFAULT_CATALOG_BASE_URL).replace(/\/+$/, "");
  const bullets = pack.highlights.map((item) => `- ${item}`).join("\n");

  return [
    `# ${pack.title}`,
    "",
    `> Канал: НейроСети 2026 (@neuro_tech2026) | Дзен: dzen.ru/neuro_hacks_ai | VK: vk.com/neuro_tech2026`,
    "",
    "## Описание",
    pack.summary,
    "",
    "## Состав пака",
    bullets,
    "",
    "## Быстрый базовый промпт",
    "```text",
    pack.quickPrompt,
    "```",
    "",
    "## Полная версия и обновления",
    `- Раздел пака: ${packUrl}`,
    `- Главный каталог: ${catalogRoot}`,
    "",
  ].join("\n");
}

/**
 * Build inline keyboard with buttons for switching between other packs and opening GitHub.
 *
 * @param {string} currentPackId
 * @param {string} [catalogBaseUrl]
 * @returns {{inline_keyboard: Array<Array<Record<string, string>>>}}
 */
export function buildOtherPacksKeyboard(currentPackId, catalogBaseUrl = DEFAULT_CATALOG_BASE_URL) {
  const otherPacks = Object.values(PACKS).filter((p) => p.id !== currentPackId);
  const rows = [];

  for (let i = 0; i < otherPacks.length; i += 2) {
    const chunk = otherPacks.slice(i, i + 2).map((p) => ({
      text: p.shortLabel,
      callback_data: `pack:${p.id}`,
    }));
    rows.push(chunk);
  }

  const base = String(catalogBaseUrl || DEFAULT_CATALOG_BASE_URL).replace(/\/+$/, "");
  rows.push([{ text: "Открыть каталог на GitHub", url: base }]);

  return { inline_keyboard: rows };
}

/**
 * Build inline keyboard for subscription gate.
 *
 * @param {string} packId
 * @param {string} channelUrl
 * @param {string} channelHandle
 * @returns {{inline_keyboard: Array<Array<Record<string, string>>>}}
 */
export function buildSubscriptionGateKeyboard(packId, channelUrl, channelHandle) {
  return {
    inline_keyboard: [
      [{ text: `Подписаться на ${channelHandle}`, url: channelUrl }],
      [{ text: "Я подписался — забрать материалы", callback_data: `check_sub:${packId}` }],
    ],
  };
}
