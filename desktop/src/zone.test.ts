/* Windows' mark on a file that came from another computer. */

import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { markFromElsewhere, zoneFor } from './zone';

const LOCAL = 'http://127.0.0.1:5171';
const MARK = '[ZoneTransfer]\r\nZoneId=3\r\n';

let folder = '';
beforeEach(() => {
	folder = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-zone-'));
});
afterEach(() => {
	fs.rmSync(folder, { recursive: true, force: true });
});

describe('which files are marked', () => {
	it('marks a file from another computer with where it came from', () => {
		expect(zoneFor('https://sift.example/api/assets/a/stream', LOCAL)).toBe(
			`${MARK}HostUrl=https://sift.example/\r\n`
		);
		expect(zoneFor('blob:http://192.168.1.20:5171/0d1e', LOCAL)).toBe(
			`${MARK}HostUrl=http://192.168.1.20:5171/\r\n`
		);
	});

	it("leaves this machine's own Sift unmarked, a saved page judged by the page that saved it", () => {
		expect(zoneFor(`${LOCAL}/api/assets/a/stream`, LOCAL)).toBeNull();
		expect(zoneFor(`blob:${LOCAL}/0d1e`, LOCAL)).toBeNull();
		expect(zoneFor('data:text/plain,hi', LOCAL, `${LOCAL}/browse`)).toBeNull();
		expect(zoneFor('data:text/plain,hi', LOCAL, 'http://192.168.1.20:5171/browse')).toBe(
			`${MARK}HostUrl=http://192.168.1.20:5171/\r\n`
		);
		expect(zoneFor('data:text/plain,hi', LOCAL)).toBe(MARK);
	});

	/* A window with nothing loaded has an empty address, which is not this machine's own Sift. */
	it('marks a file saved from a window with no address', () => {
		expect(zoneFor('data:text/plain,hi', LOCAL, '')).toBe(MARK);
	});
});

describe('the mark', () => {
	it.runIf(process.platform === 'win32')(
		'is written beside the file and kept through a rename',
		() => {
			const file = path.join(folder, 'clip.mp4.partial');
			fs.writeFileSync(file, 'data');
			expect(markFromElsewhere(file, MARK)).toBe(true);
			const finished = path.join(folder, 'clip.mp4');
			fs.renameSync(file, finished);
			expect(fs.readFileSync(`${finished}:Zone.Identifier`, 'utf8')).toBe(MARK);
			expect(fs.readFileSync(finished, 'utf8')).toBe('data');
		}
	);

	it.runIf(process.platform === 'win32')('keeps a mark that is already there', () => {
		const file = path.join(folder, 'saved.zip');
		fs.writeFileSync(file, 'zip');
		fs.writeFileSync(`${file}:Zone.Identifier`, 'first');
		expect(markFromElsewhere(file, MARK)).toBe(true);
		expect(fs.readFileSync(`${file}:Zone.Identifier`, 'utf8')).toBe('first');
	});

	it('writes nothing for no mark, off Windows, or where it cannot be written', () => {
		const file = path.join(folder, 'clip.mp4');
		fs.writeFileSync(file, 'data');
		expect(markFromElsewhere(file, null)).toBe(false);
		expect(markFromElsewhere(file, MARK, 'linux')).toBe(false);
		expect(markFromElsewhere(path.join(folder, 'missing', 'x'), MARK, 'win32')).toBe(false);
	});
});
