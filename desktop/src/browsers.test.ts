/* Reading the machine's browsers out of the registry, and refusing to open anything else. */

import { EventEmitter } from 'node:events';

import { beforeEach, describe, expect, it, vi } from 'vitest';

/* No test here asks the registry or starts a browser: what would be run is recorded. */
const run = vi.hoisted(() => ({ execFile: vi.fn(), spawn: vi.fn() }));
vi.mock('node:child_process', async (original) => ({
	...(await original<typeof import('node:child_process')>()),
	...run
}));

import { defaultValue, executableFrom, installed, isWebAddress, openIn } from './browsers';

describe('the executable in a registry command', () => {
	it('takes a quoted path whole, spaces and all', () => {
		expect(executableFrom('"C:\\Program Files\\Firefox\\firefox.exe" -osint -url "%1"')).toBe(
			'C:\\Program Files\\Firefox\\firefox.exe'
		);
	});

	/* Splitting on spaces gives `C:\Program`, which is not a file, and the failure arrives later
	   as a link that silently does nothing. */
	it('does not stop at the first space in an unquoted path', () => {
		expect(executableFrom('C:\\Program Files\\Chrome\\chrome.exe --single-argument %1')).toBe(
			'C:\\Program Files\\Chrome\\chrome.exe'
		);
	});

	it('answers nothing for a command with no executable in it', () => {
		expect(executableFrom('')).toBeNull();
		expect(executableFrom('"unterminated')).toBeNull();
		expect(executableFrom('rundll32 something')).toBeNull();
	});
});

describe('the default value of a key', () => {
	it('keeps the spaces inside the value', () => {
		/* Taking the LAST field would give `Files\Firefox\firefox.exe" ...`, which is why this
		   reads everything after the type rather than splitting on whitespace. */
		const printed =
			'HKEY_LOCAL_MACHINE\\Software\\Clients\\StartMenuInternet\\FIREFOX.EXE\r\n' +
			'    (Default)    REG_SZ    Mozilla Firefox\r\n';
		expect(defaultValue(printed)).toBe('Mozilla Firefox');
	});

	it('reads an expandable string too, which is what several browsers register', () => {
		expect(defaultValue('    (Default)    REG_EXPAND_SZ    %ProgramFiles%\\x\\y.exe')).toBe(
			'%ProgramFiles%\\x\\y.exe'
		);
	});

	it('answers nothing when the key has no default value', () => {
		expect(defaultValue('    Something    REG_SZ    else')).toBeNull();
		expect(defaultValue('')).toBeNull();
	});
});

describe('the list of browsers', () => {
	/** A registry that answers the way reg.exe does, from a table of keys. */
	function registry(entries: Record<string, { name?: string; command?: string }>) {
		const root = 'HKEY_LOCAL_MACHINE\\Software\\Clients\\StartMenuInternet';
		return async (args: string[]): Promise<string> => {
			const key = args[1];
			if (key.toLowerCase().endsWith('startmenuinternet')) {
				// Only HKLM answers; HKCU is empty, which is the ordinary shape on most machines.
				if (!key.startsWith('HKLM')) return '';
				return [root, ...Object.keys(entries).map((one) => `${root}\\${one}`)].join('\r\n');
			}
			const named = Object.entries(entries).find(([one]) => key.includes(one));
			if (named === undefined) return '';
			const [, entry] = named;
			if (key.endsWith('shell\\open\\command')) {
				return entry.command ? `    (Default)    REG_SZ    ${entry.command}` : '';
			}
			return entry.name ? `    (Default)    REG_SZ    ${entry.name}` : '';
		};
	}

	it('lists what is installed, by the name a person would recognise', async () => {
		const found = await installed(
			registry({
				'FIREFOX.EXE': { name: 'Mozilla Firefox', command: '"C:\\ff\\firefox.exe" -url "%1"' },
				Chrome: { name: 'Google Chrome', command: '"C:\\gc\\chrome.exe" -- "%1"' }
			})
		);

		expect(found.map((one) => one.name)).toEqual(['Google Chrome', 'Mozilla Firefox']);
		// The real path, not the lower-cased key it was deduplicated under: this is what gets
		// started, and what somebody reads back in the settings file.
		expect(found.map((one) => one.id)).toEqual(['C:\\gc\\chrome.exe', 'C:\\ff\\firefox.exe']);
	});

	/* Both hives and both registry views are asked, so one browser can be found up to four
	   times. */
	it('counts a browser found in several places once', async () => {
		const found = await installed(
			registry({ Chrome: { name: 'Google Chrome', command: '"C:\\gc\\chrome.exe"' } })
		);

		expect(found).toHaveLength(1);
	});

	/* Several browsers leave the display name unset and are known only by their key. */
	it('falls back to the key name when a browser sets no display name', async () => {
		const found = await installed(
			registry({ 'FIREFOX.EXE': { command: '"C:\\ff\\firefox.exe"' } })
		);

		expect(found[0].name).toBe('FIREFOX.EXE');
	});

	it('skips a key with no command, rather than offering something it cannot start', async () => {
		const found = await installed(registry({ Broken: { name: 'Half installed' } }));

		expect(found).toEqual([]);
	});

	/* The container key is in its own listing. Without the guard it becomes a browser called
	   `StartMenuInternet` that cannot be started. */
	it('does not offer the container key itself as a browser', async () => {
		const found = await installed(
			registry({ Chrome: { name: 'Google Chrome', command: '"C:\\gc\\chrome.exe"' } })
		);

		expect(found.every((one) => !one.name.includes('StartMenuInternet'))).toBe(true);
	});
});

describe('what may be opened at all', () => {
	/* `shell.openExternal` hands an address to Windows, which opens it with whatever is
	   registered for its scheme. */
	it('accepts a web address', () => {
		expect(isWebAddress('https://example.com/a?b=c')).toBe(true);
		expect(isWebAddress('http://192.168.1.20:5171/')).toBe(true);
	});

	it('refuses everything else, including the ones that look harmless', () => {
		for (const address of [
			'file:///C:/Windows/System32/calc.exe',
			'ms-settings:privacy',
			'mailto:someone@example.com',
			'javascript:alert(1)',
			'not an address at all',
			''
		]) {
			expect(isWebAddress(address), address).toBe(false);
		}
	});

	it('will not start a browser for an address it would refuse', () => {
		/* Checked before the executable is even looked for, so a refused scheme cannot reach a
		   process launch by way of a browser that happens to exist. */
		expect(openIn('C:\\gc\\chrome.exe', 'file:///C:/Windows/System32/calc.exe')).toBe(false);
	});

	it('says so rather than claiming success when the chosen browser is gone', () => {
		/* `spawn` reports a missing executable asynchronously, long after the caller has been
		   told the link opened. */
		expect(openIn('C:\\this\\was\\uninstalled.exe', 'https://example.com')).toBe(false);
	});
});

describe('asking the registry itself', () => {
	type Answered = (error: Error | null, out: string) => void;

	beforeEach(() => {
		run.execFile.mockReset();
	});

	it('runs reg.exe without a window, and lists what it prints', async () => {
		const key = 'HKEY_LOCAL_MACHINE\\Software\\Clients\\StartMenuInternet\\FIREFOX.EXE';
		run.execFile.mockImplementation((_file, args: string[], _options, done: Answered) => {
			if (args[1] === key) return done(null, '    (Default)    REG_SZ    Mozilla Firefox\r\n');
			if (args[1]?.startsWith(key))
				return done(null, '    (Default)    REG_SZ    "C:\\ff.exe"\r\n');
			return done(null, `${key}\r\n`);
		});

		expect(await installed()).toEqual([{ id: 'C:\\ff.exe', name: 'Mozilla Firefox' }]);
		expect(run.execFile.mock.calls[0]?.slice(0, 3)).toEqual([
			'reg.exe',
			['query', 'HKLM\\Software\\Clients\\StartMenuInternet', '/reg:64'],
			{ timeout: 5000, windowsHide: true }
		]);
	});

	it('lists nothing when the query fails, whatever it printed first', async () => {
		run.execFile.mockImplementation((_file, _args, _options, done: Answered) =>
			done(new Error('timed out'), 'HKLM\\Software\\Clients\\StartMenuInternet\\Chrome')
		);

		expect(await installed()).toEqual([]);
		/* The four listings and nothing under them. */
		expect(run.execFile).toHaveBeenCalledTimes(4);
	});
});

describe('opening a link in the chosen browser', () => {
	/* An executable that is certainly there; it is never started. */
	const BROWSER = process.execPath;

	beforeEach(() => {
		run.spawn.mockReset();
	});

	it('starts it with the address alone, on its own, and outlives a failure told later', () => {
		const child = Object.assign(new EventEmitter(), { unref: vi.fn() });
		run.spawn.mockReturnValue(child);

		expect(openIn(BROWSER, 'https://example.com/a')).toBe(true);

		expect(run.spawn).toHaveBeenCalledExactlyOnceWith(BROWSER, ['https://example.com/a'], {
			detached: true,
			stdio: 'ignore'
		});
		expect(child.unref).toHaveBeenCalledOnce();
		/* An 'error' nobody listens for is thrown, and would take Sift down with it. */
		expect(() => child.emit('error', new Error('access denied'))).not.toThrow();
	});

	/* Windows refuses a file that is not a program from inside the call. */
	it('says so when Windows refuses to start it', () => {
		run.spawn.mockImplementation(() => {
			throw new Error('spawn UNKNOWN');
		});

		expect(openIn(BROWSER, 'https://example.com')).toBe(false);
	});
});
