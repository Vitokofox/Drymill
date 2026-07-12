(function () {
    'use strict';

    function shouldEnhance(selectEl) {
        if (!selectEl) return false;
        if (selectEl.classList.contains('flatpickr-monthDropdown-months')) return false;
        if (selectEl.hasAttribute('data-dropdown-skip')) return false;
        return true;
    }

    function enhanceSelect(selectEl) {
        if (!shouldEnhance(selectEl)) return;
        if (!selectEl.classList.contains('dm-dropdown')) {
            selectEl.classList.add('dm-dropdown');
        }
    }

    function enhanceAll(root) {
        var scope = root || document;
        var selects = scope.querySelectorAll('select');
        selects.forEach(enhanceSelect);
    }

    function observeDynamicSelects() {
        var observer = new MutationObserver(function (mutations) {
            mutations.forEach(function (mutation) {
                mutation.addedNodes.forEach(function (node) {
                    if (!node || node.nodeType !== 1) return;
                    if (node.tagName === 'SELECT') {
                        enhanceSelect(node);
                        return;
                    }
                    enhanceAll(node);
                });
            });
        });

        observer.observe(document.body, {
            childList: true,
            subtree: true
        });
    }

    document.addEventListener('DOMContentLoaded', function () {
        enhanceAll(document);
        observeDynamicSelects();
    });
})();
