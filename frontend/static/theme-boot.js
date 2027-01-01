(function () {
	try {
		var raw = localStorage.getItem('sift.theme');
		if (!raw) return;
		var choice = JSON.parse(raw);
		var root = document.documentElement;
		var sane = /^[a-z][a-z0-9-]{0,23}$/;
		// BEGIN carried faces: written by scripts/write_theme_boot.js. Edit the json.
		var carried = {
			display: { grotesk: 'space-grotesk', geist: 'geist-mono' },
			body: { archivo: 'instrument-sans', grotesk: 'inter', manrope: 'public-sans' }
		};
		// END carried faces
		var parts = [
			['base', 'base'],
			['accent', 'accent'],
			['faceDisplay', 'face-display', 'display'],
			['faceBody', 'face-body', 'body']
		];
		parts.forEach(function (part) {
			var value = choice ? choice[part[0]] : undefined;
			if (typeof value !== 'string' && part[2]) {
				value = choice ? choice.face : undefined;
			}
			var older = part[2] && carried[part[2]];
			if (
				older &&
				typeof value === 'string' &&
				Object.prototype.hasOwnProperty.call(older, value)
			) {
				value = older[value];
			}
			if (typeof value === 'string' && sane.test(value)) {
				root.setAttribute('data-' + part[1], value);
			}
		});

		// BEGIN grounds: written by scripts/write_theme_boot.js. Edit app.css.
		var grounds = {
			midnight: '#0a0b10',
			chrome: '#15171b',
			graphite: '#0d0f13',
			obsidian: '#050505'
		};
		// END grounds
		var bar = document.querySelector('meta[name="theme-color"]');
		var worn = root.getAttribute('data-base');
		if (bar && Object.prototype.hasOwnProperty.call(grounds, worn)) {
			bar.setAttribute('content', grounds[worn]);
		}

		var roles = {
			accent: '--p-accent',
			hover: '--p-accent-hover',
			text: '--p-accent-text',
			bg: '--p-accent-bg',
			ring: '--p-accent-ring-line'
		};
		var colour = /^#[0-9a-f]{6}$/i;
		var custom = choice && choice.custom;
		if (custom && choice.accent === 'custom') {
			Object.keys(roles).forEach(function (role) {
				var value = custom[role];
				if (typeof value === 'string' && colour.test(value)) {
					root.style.setProperty(roles[role], value);
				}
			});
		}
	} catch (ignored) {}
})();

(function () {
	var WAIT_MS = 15000;
	var STYLE =
		'.not-loaded{position:fixed;inset:0;z-index:1;display:grid;place-items:center;' +
		'align-content:center;gap:var(--space-3,12px);padding:var(--space-6,24px);text-align:center;' +
		'color-scheme:dark;background:var(--sift-bg,var(--not-loaded-ground,Canvas));' +
		'color:var(--sift-ink-2,CanvasText);font:var(--text-body,0.875rem/1.5 system-ui,sans-serif)}' +
		'.not-loaded h1{margin:0 0 var(--space-2,8px);font:var(--text-h2,600 1.125rem/1.3 system-ui,sans-serif);' +
		'color:var(--sift-ink,CanvasText)}' +
		'.not-loaded p{margin:calc(1em - var(--space-2,8px)) 0 1em}' +
		'.not-loaded button{min-block-size:var(--control-height,36px);' +
		'padding:0 var(--space-4,16px);border:1px solid var(--sift-line-strong,GrayText);' +
		'border-radius:var(--radius-md,10px);background:var(--sift-surface-2,Canvas);' +
		'color:var(--sift-ink,CanvasText);font:inherit;cursor:pointer}' +
		'.not-loaded button:hover{background:color-mix(in srgb,currentColor var(--layer-hover,8%),' +
		'var(--sift-surface-2,Canvas))}';

	var bar = document.querySelector('meta[name="theme-color"]');
	var ground = bar && bar.getAttribute('content');
	var screen = null;

	function add(name, words) {
		var made = document.createElement(name);
		made.textContent = words;
		screen.appendChild(made);
		return made;
	}

	function say() {
		if (screen) return;
		clearTimeout(waiting);
		screen = document.createElement('main');
		screen.className = 'not-loaded';
		if (ground) screen.style.setProperty('--not-loaded-ground', ground);
		add('style', STYLE);
		add('h1', "Sift didn't load");
		add(
			'p',
			"Some of its files haven't arrived from the computer running Sift. The connection may have dropped."
		);
		var again = add('button', 'Try again');
		again.type = 'button';
		again.addEventListener('click', function () {
			location.reload();
		});
		Array.prototype.slice.call(document.body.children).forEach(function (one) {
			if (!one.classList.contains('app-root')) one.remove();
		});
		document.title = 'Sift';
		document.body.appendChild(screen);
	}

	var waiting = setTimeout(say, WAIT_MS);
	// quirk: A script file that import() cannot load is an unhandled rejection, not an error event
	window.addEventListener('unhandledrejection', say);
	document.addEventListener(
		'sift:started',
		function () {
			clearTimeout(waiting);
			window.removeEventListener('unhandledrejection', say);
			if (screen) screen.remove();
		},
		{ once: true }
	);
})();
