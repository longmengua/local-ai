// Seed Open WebUI's existing machine preference and include its models on new chats.
(() => {
    const machine = document.currentScript?.dataset.machine || 'local-windows-agent';
    const isHome = () => window.location.pathname === '/';
    const applyMachine = () => {
        if (isHome()) localStorage.setItem('selectedMachineId', machine);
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
