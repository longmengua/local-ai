// Seed Open WebUI's existing machine preference and include its models on new chats.
(() => {
    const permissionLabels = {
        full: 'Full access',
        ask: 'Ask for approval',
        auto: 'Auto'
    };
    window.localAIComposer = {
        updatePermissions(select, features, mode, translate) {
            const wrapper = select.parentElement;
            wrapper.hidden = !features?.enable_tool_permissions;
            if (wrapper.hidden) return;
            const modes = features.enable_tool_permissions_auto ? ['full', 'ask', 'auto'] : ['full', 'ask'];
            const labels = modes.map((value) => translate(permissionLabels[value]));
            if (select.options.length !== modes.length ||
                modes.some((value, index) => select.options[index].text !== labels[index])) {
                select.replaceChildren(...modes.map((value, index) => new Option(labels[index], value)));
            }
            select.setAttribute('aria-label', translate('Tool Permissions'));
            select.title = translate('Tool Permissions');
            select.value = modes.includes(mode) ? mode : 'ask';
        }
    };
    const number = new Intl.NumberFormat(document.documentElement.lang || 'zh-TW');
    window.localAIUsage = (anchor, usage = {}) => {
        const measured = (value) => Number.isSafeInteger(value) && value >= 0;
        const input = usage.input_tokens ?? usage.prompt_tokens ?? usage.prompt_eval_count;
        const output = usage.output_tokens ?? usage.completion_tokens ?? usage.eval_count;
        const total = usage.total_tokens ?? (measured(input) && measured(output) ? input + output : undefined);
        const contextWindow = usage.model_context_window;
        const items = [
            [measured(contextWindow) && contextWindow > 0 ? '輸入／上下文上限' : '輸入（上下文）', input,
                measured(contextWindow) && contextWindow > 0 ? contextWindow : undefined],
            ['輸出', output],
            ['合計', total]
        ];
        const details = items.filter(([, value]) => measured(value)).map(([label, value, limit]) =>
            `${label} ${number.format(value)}${limit === undefined ? '' : ` / ${number.format(limit)}`}`);
        let summary = anchor.nextElementSibling;
        if (!summary?.hasAttribute('data-local-ai-token-usage')) {
            if (!details.length) return;
            summary = document.createElement('span');
            summary.setAttribute('data-local-ai-token-usage', '');
            summary.className = 'text-xs text-base-600 dark:text-base-400';
            anchor.after(summary);
        }
        summary.textContent = details.length ? `${details.join(' · ')} tokens` : '';
    };
    const machine = document.currentScript?.dataset.machine;
    const chatOnly = document.currentScript?.dataset.chatOnly === '1';
    const model = document.currentScript?.dataset.model;
    if (model && window.location.pathname === '/' &&
        sessionStorage.getItem('local-ai-runtime-model') !== model) {
        // WebUI consumes this key before account defaults on the first new chat.
        sessionStorage.setItem('selectedModels', JSON.stringify([model]));
        sessionStorage.setItem('local-ai-runtime-model', model);
    }
    if (!machine && !chatOnly) return;
    const isHome = () => window.location.pathname === '/';
    const applyMachine = () => {
        if (!isHome()) return;
        if (chatOnly) {
            localStorage.removeItem('selectedMachineId');
            localStorage.removeItem('selectedTerminalId');
        } else {
            localStorage.setItem('selectedMachineId', machine);
        }
    };
    applyMachine();
    window.addEventListener('popstate', applyMachine);
    // The upstream SPA can keep the prior model list when a saved chat is open.
    // A new chat starts on the same boot path as a fresh homepage load.
    document.addEventListener('click', (event) => {
        if (!(event.target instanceof Element) ||
            !event.target.closest('#new-chat-button, #sidebar-new-chat-button')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        window.location.assign('/');
    }, true);
    for (const method of ['pushState', 'replaceState']) {
        const original = window.history[method].bind(window.history);
        window.history[method] = (...args) => {
            const wasSavedChat = window.location.pathname.startsWith('/c/');
            const result = original(...args);
            applyMachine();
            if (wasSavedChat && isHome()) window.location.reload();
            return result;
        };
    }

    if (chatOnly) return;
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
        if (!isHome() || typeof input !== 'string') return originalFetch(input, init);
        const url = new URL(input, window.location.href);
        if (url.origin !== window.location.origin || url.pathname !== '/api/models' ||
            url.searchParams.has('machine_id') || url.searchParams.has('terminal_id')) {
            return originalFetch(input, init);
        }
        url.searchParams.set('machine_id', machine);
        return originalFetch(url.href, init);
    };
})();
