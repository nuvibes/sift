/* The door's press, against a page that counts every write to its fields: what was typed is read
 * once, at the press, and never written, through the server starting, checking and refusing. */

import * as fs from 'node:fs';
import * as path from 'node:path';

import { describe, expect, it } from 'vitest';

import { wireDoor, type DoorIpc } from './door-preload';
import { checkShown, DOOR_SIGN_IN, DOOR_START, DOOR_STATE, DOOR_WORDS, doorPage } from './door';

/** A field whose value only the person types; any write from the code is counted. */
class Field {
	writes = 0;
	focused = 0;
	private typed = '';
	get value(): string {
		return this.typed;
	}
	set value(next: string) {
		this.writes += 1;
		this.typed = next;
	}
	type(text: string): void {
		this.typed += text;
	}
	focus(): void {
		this.focused += 1;
	}
}

function scene({
	button: drawn = true,
	plain = false
}: { button?: boolean; plain?: boolean | 'older' } = {}) {
	const username = new Field();
	const password = new Field();
	const problem = { textContent: '' };
	const attributes = new Map<string, string>();
	const button = {
		textContent: DOOR_WORDS.action as string,
		dataset: {
			action: DOOR_WORDS.action,
			starting: DOOR_WORDS.starting
		} as Record<string, string>,
		setAttribute: (name: string, value: string) => attributes.set(name, value),
		removeAttribute: (name: string) => attributes.delete(name)
	};
	/* The plain starting door's one line, with the words the page carries for it. */
	const line = {
		textContent: DOOR_WORDS.starting as string,
		dataset: { starting: DOOR_WORDS.starting, libraryCheck: DOOR_WORDS.libraryCheck } as Record<
			string,
			string
		>
	};
	/* The check's block, on either door. */
	const check = { hidden: true };
	const checkSaid = { textContent: '' };
	const bar = { hidden: true, value: 0 };
	const code = new Field();
	const codeRow = { hidden: true };
	const byId: Record<string, unknown> = {
		'door-username': username,
		'door-password': password,
		'door-code': code,
		'door-code-row': codeRow,
		'door-problem': problem,
		...(plain === 'older' ? {} : { 'door-check': check }),
		...(plain === 'older' ? {} : { 'door-check-said': checkSaid, 'door-check-bar': bar }),
		...(drawn ? { 'door-action': button } : {}),
		...(plain ? { 'door-starting': line } : {})
	};
	let submit: ((event: { preventDefault(): void }) => void) | null = null;
	const doc = {
		getElementById: (id: string) => byId[id] ?? null,
		addEventListener: (type: string, listener: (event: { preventDefault(): void }) => void) => {
			if (type === 'submit') submit = listener;
		}
	} as unknown as Document;

	const asked: unknown[][] = [];
	let answer: (value: unknown) => void = () => {};
	let refuse: (error: Error) => void = () => {};
	let state: ((event: unknown, ...args: unknown[]) => void) | null = null;
	let start: ((event: unknown, ...args: unknown[]) => void) | null = null;
	const ipc: DoorIpc = {
		invoke: (channel, ...args) => {
			asked.push([channel, ...args]);
			return new Promise((settle, fail) => {
				answer = settle;
				refuse = fail;
			});
		},
		on: (channel, listener) => {
			if (channel === DOOR_STATE) state = listener;
			if (channel === DOOR_START) start = listener;
		}
	};
	wireDoor(doc, ipc);
	let prevented = 0;
	return {
		username,
		password,
		code,
		codeRow,
		problem,
		button,
		busy: () => attributes.get('aria-busy') === 'true',
		asked,
		prevented: () => prevented,
		press: () => submit?.({ preventDefault: () => (prevented += 1) }),
		tell: (said: string) => state?.(null, said),
		line,
		check,
		checkSaid,
		bar,
		tellStart: (shown: unknown) => start?.(null, shown),
		answer: async (value: unknown) => {
			answer(value);
			await new Promise((done) => setImmediate(done));
		},
		fail: async () => {
			refuse(new Error('the shell went away'));
			await new Promise((done) => setImmediate(done));
		}
	};
}

describe('the door preload', () => {
	it('imports nothing but electron, which is all a sandboxed preload can require', () => {
		const source = fs.readFileSync(path.join(__dirname, 'door-preload.ts'), 'utf8');
		const imported = [...source.matchAll(/^\s*import\s[^;]*?from\s+'([^']+)'/gm)].map(
			(one) => one[1]
		);
		expect(imported).toEqual(['electron']);
		expect(source).not.toMatch(/\brequire\(/);
	});
});

describe('the library check after an update', () => {
	it('is said on the plain starting door for as long as the start says it, then the starting words return', () => {
		const door = scene({ plain: true });
		door.tellStart({});
		expect(door.line.textContent).toBe(DOOR_WORDS.libraryCheck);
		door.tellStart(null);
		expect(door.line.textContent).toBe(DOOR_WORDS.starting);
	});

	it('shows how far it is under the form, before a press and beside a held one', () => {
		const door = scene();
		door.tellStart({ said: 'At least 3.0 of 12.0 GB read', percent: 25 });
		expect(door.check.hidden).toBe(false);
		expect(door.checkSaid.textContent).toBe('At least 3.0 of 12.0 GB read');
		expect([door.bar.hidden, door.bar.value]).toEqual([false, 25]);
		expect(door.button.textContent).toBe(DOOR_WORDS.action);

		door.username.type('alex');
		door.password.type('correct horse');
		door.press();
		door.tell('starting');
		expect(door.button.textContent).toBe(DOOR_WORDS.starting);
		door.tellStart(null);
		expect(door.check.hidden).toBe(true);
	});

	it('is out of sight until a start says it: the rule that hides comes after the one that lays it out', () => {
		const { html } = doorPage('sign-in', '0a0b10');
		expect(html).toMatch(/id="door-check" hidden/);
		expect(html.indexOf('.check{display')).toBeGreaterThan(0);
		expect(html.indexOf('[hidden]{display:none}')).toBeGreaterThan(html.indexOf('.check{display'));
	});

	it('shows no bar until the server says how far it is', () => {
		const door = scene({ plain: true });
		door.tellStart({});
		expect(door.check.hidden).toBe(false);
		expect(door.checkSaid.textContent).toBe('');
		expect(door.bar.hidden).toBe(true);
	});

	it('leaves alone a page that has no place for it', () => {
		const door = scene({ plain: 'older' });
		door.tellStart({ said: 'x', percent: 1 });
		expect(door.line.textContent).toBe(DOOR_WORDS.libraryCheck);
		expect(door.checkSaid.textContent).toBe('');
	});

	it.each([
		[{}, {}],
		[{ read: 0, whole: 0 }, {}],
		[
			{ read: 0, whole: 18_400_000_000 },
			{ said: '0.0 of 18.4 GB read', percent: 0 }
		],
		[
			{ read: 9_250_000_000, whole: 18_400_000_000, secondsLeft: 184 },
			{ said: 'At least 9.3 of 18.4 GB read, about 3 minutes left', percent: 50 }
		],
		[
			{ read: 17_000_000_000, whole: 18_400_000_000, secondsLeft: 61 },
			{ said: 'At least 17.0 of 18.4 GB read, about 1 minute left', percent: 92 }
		],
		[
			{ read: 18_000_000_000, whole: 18_400_000_000, secondsLeft: 9 },
			{ said: 'At least 18.0 of 18.4 GB read, under a minute left', percent: 97 }
		],
		[
			{ read: 640_000_000, whole: 640_000_000 },
			{
				said: `All 640.0 MB read. Finishing the check${String.fromCodePoint(0x2026)}`,
				percent: 100
			}
		],
		[
			{ read: 1, whole: 900 },
			{ said: 'At least 1 of 900 B read', percent: 0 }
		]
	])('says %o as %o', (check, shown) => {
		expect(checkShown(check)).toEqual(shown);
	});

	it('finds its words on both doors as the shell draws them', () => {
		const words = `data-library-check="${DOOR_WORDS.libraryCheck}"`;
		expect(doorPage('starting', '0a0b10').html).toContain(`id="door-starting"`);
		expect(doorPage('starting', '0a0b10').html).toContain(words);
		for (const kind of ['starting', 'sign-in'] as const) {
			const { html } = doorPage(kind, '0a0b10');
			expect(html).toContain(DOOR_WORDS.libraryCheckWhy);
			expect(html).toContain(DOOR_WORDS.libraryCheck);
			for (const id of ['door-check', 'door-check-said', 'door-check-bar']) {
				expect(html).toContain(`id="${id}"`);
			}
		}
		expect(DOOR_WORDS.libraryCheck).toBe(
			`Checking your library after an update${String.fromCodePoint(0x2026)}`
		);
	});
});

describe('the door press', () => {
	it('is heard from the start, and never lets the page send the form itself', () => {
		const door = scene();
		door.press();
		expect(door.prevented()).toBe(1);
		expect(door.asked).toEqual([]);
	});

	it('sends what was typed, and keeps it through the server starting and becoming ready', async () => {
		const door = scene();
		door.username.type('alex');
		door.password.type('correct horse');
		door.press();
		expect(door.asked).toEqual([[DOOR_SIGN_IN, 'alex', 'correct horse']]);

		door.tell('starting');
		expect(door.button.textContent).toBe(DOOR_WORDS.starting);
		expect(door.busy()).toBe(true);
		/* A second press while the first is held sends nothing more. */
		door.press();
		expect(door.asked).toHaveLength(1);

		door.tell('checking');
		expect(door.button.textContent).toBe(DOOR_WORDS.action);
		await door.answer({ ok: true });

		expect(door.busy()).toBe(true);
		expect(door.username.value).toBe('alex');
		expect(door.password.value).toBe('correct horse');
		expect(door.username.writes + door.password.writes).toBe(0);
	});

	it('says a refusal under the fields, keeps them, and takes the next press', async () => {
		const door = scene();
		door.username.type('alex');
		door.password.type('wrong');
		door.press();
		await door.answer({ ok: false, problem: DOOR_WORDS.refused });

		expect(door.problem.textContent).toBe(DOOR_WORDS.refused);
		expect(door.busy()).toBe(false);
		expect(door.button.textContent).toBe(DOOR_WORDS.action);
		expect(door.password.focused).toBe(1);
		expect(door.username.writes + door.password.writes).toBe(0);

		door.password.type('!');
		door.press();
		expect(door.asked.at(-1)).toEqual([DOOR_SIGN_IN, 'alex', 'wrong!']);
		expect(door.problem.textContent).toBe('');
	});

	it('shows the code field when the server asks, and sends the code with the same pair', async () => {
		const door = scene();
		door.username.type('alex');
		door.password.type('pw');
		door.press();
		expect(door.asked.at(-1)).toEqual([DOOR_SIGN_IN, 'alex', 'pw']);
		await door.answer({ ok: false, problem: '', code: true });

		expect(door.codeRow.hidden).toBe(false);
		expect(door.code.focused).toBe(1);
		/* Nothing goes until a code is typed. */
		door.press();
		expect(door.asked).toHaveLength(1);
		door.code.type(' 123456 ');
		door.press();
		expect(door.asked.at(-1)).toEqual([DOOR_SIGN_IN, 'alex', 'pw', '123456']);
		await door.answer({ ok: false, problem: 'That code is not right.', code: true });
		expect(door.problem.textContent).toBe('That code is not right.');
		expect(door.username.writes + door.password.writes + door.code.writes).toBe(0);
	});

	it('takes the next press after the shell could not be asked, with nothing typed lost', async () => {
		const door = scene();
		door.username.type('alex');
		door.password.type('pw');
		door.press();
		await door.fail();
		expect(door.busy()).toBe(false);
		expect(door.username.value + door.password.value).toBe('alexpw');
		door.press();
		expect(door.asked).toHaveLength(2);
	});

	it('a page without its button still sends the press', () => {
		const door = scene({ button: false });
		door.username.type('alex');
		door.password.type('pw');
		door.press();
		expect(door.asked).toHaveLength(1);
	});

	it('sends nothing while a field is empty, and a state outside a press changes nothing', () => {
		const door = scene();
		door.tell('starting');
		expect(door.button.textContent).toBe(DOOR_WORDS.action);
		door.username.type('alex');
		door.press();
		expect(door.asked).toEqual([]);
	});
});
