/* The theme, on the page before anything is drawn; and, below it, what the page says when Sift's own
 * scripts never start.
 *
 * WHY THIS FILE EXISTS AT ALL. The chosen theme lives on the server, because it belongs to an
 * account rather than to a browser, so it arrives one request after the page does. Left to that,
 * every load paints the default near-black with the blue accent, and then everything changes colour
 * a moment later. That flash is the most visible bug a theming feature can have, and it happens on
 * every single page load rather than occasionally.
 *
 * So the choice is mirrored into this browser's own storage whenever it is set or read, and this
 * runs before the first paint and puts it back. The server stays the source of truth; this is only
 * the fast path, and a mirror that disagrees is corrected within the same second by the store.
 *
 * WHY IT IS A SEPARATE FILE rather than a few lines inside the page. The policy Sift serves refuses
 * inline scripts unless each one is named by the hash of its own contents, and the build names
 * exactly one: the framework's bootstrap. An inline script here would be refused by the browser,
 * silently, leaving the flash it was written to prevent. Fetched from Sift's own origin it needs no
 * exception at all, and because the browser finds it while parsing the same <head> that names the
 * stylesheet, the two are fetched together and it costs no extra wait.
 *
 * It is deliberately plain, old JavaScript with no imports: it has to run before the module graph
 * exists, and anything it throws would stop the page. Hence the try, and hence doing nothing at all
 * if there is nothing to do: an unstyled attribute is simply the default theme, which is correct.
 */
(function () {
	try {
		var raw = localStorage.getItem('sift.theme');
		if (!raw) return;
		var choice = JSON.parse(raw);
		var root = document.documentElement;
		// Shape only, not a list of the themes that exist. Keeping the real list in one place means
		// there is no second copy here to fall out of date, and a value no stylesheet rule matches
		// simply leaves the default in force, which is the right answer for a stale or edited mirror.
		var sane = /^[a-z][a-z0-9-]{0,23}$/;
		// What a font FAMILY's name meant in each role, for a copy written before each face had a
		// name of its own: `grotesk` was Space Grotesk as the main font and Inter as the secondary.
		// The same table the store reads, written in here from `src/lib/theme/carried-faces.json`
		// by `scripts/write_theme_boot.js`, because this file cannot import it.
		// BEGIN carried faces: written by scripts/write_theme_boot.js. Edit the json.
		var carried = {
			display: { grotesk: 'space-grotesk', geist: 'geist-mono' },
			body: { archivo: 'instrument-sans', grotesk: 'inter', manrope: 'public-sans' }
		};
		// END carried faces
		// The attribute each part is stamped on, and the role its older family names are read in.
		// An older copy may hold one `face` that named a PAIRING rather than `faceDisplay` and
		// `faceBody`; that name is read as both halves, which is what it meant, so the one load after
		// an update does not flash the default pairing.
		var parts = [
			['base', 'base'],
			['accent', 'accent'],
			['faceDisplay', 'face-display', 'display'],
			['faceBody', 'face-body', 'body']
		];
		parts.forEach(function (part) {
			var value = choice ? choice[part[0]] : undefined;
			// The older name, and only where it meant something: a missing base is not a face.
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

		// The browser's own bar takes the base's canvas colour. From a table, because the stylesheet
		// that names the colours has not loaded yet.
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

		// The seventh accent, which is a colour somebody chose rather than a block in the
		// stylesheet. THE MIRROR CARRIES THE FIVE FINISHED VALUES, not the colour they came from:
		// this file runs before the module graph exists and cannot import the derivation, and a
		// second copy of that arithmetic here is the one thing that must not exist. The store
		// re-derives and overwrites within the same second, so a stale copy costs a frame.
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
	} catch (ignored) {
		// Storage can be unavailable or full, and the mirror can be anything at all. None of that is
		// worth a broken page: without it the app opens in the default theme and corrects itself when
		// the server answers.
	}
})();

/* The one screen that needs none of Sift's other files.
 *
 * Every other message is drawn by the app, so when one of the files the app starts from is lost or
 * never comes, there is nothing left to say so and the window stays empty. This file has already
 * run by then. It listens for the start failing, or taking longer than the app itself waits for an
 * answer, and says it; the root layout sends `sift:started` once it is on the page, which ends the
 * watch and takes the message away if a slow start got there after all.
 *
 * The words sit beside the layout's own "Sift isn't answering", and the look is that screen's. The
 * stylesheet may be among what was lost, so each token has the browser's own value behind it.
 */
(function () {
	// As long as `DRAW_WAIT_MS` in `src/lib/shell/unreachable.ts`.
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
		// The framework may have drawn its bare error page in place of the page's own box. That box
		// itself is kept: a start that is only slow still draws into it.
		Array.prototype.slice.call(document.body.children).forEach(function (one) {
			if (!one.classList.contains('app-root')) one.remove();
		});
		document.title = 'Sift';
		document.body.appendChild(screen);
	}

	var waiting = setTimeout(say, WAIT_MS);
	// A lost file is a refused import, and nothing in the page's bootstrap catches one.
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
