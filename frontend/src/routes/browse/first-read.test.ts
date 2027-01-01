import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';

const source = readFileSync('src/routes/browse/+page.svelte', 'utf8');
const scanNow = source.slice(
	source.indexOf('{#snippet scanNow()}'),
	source.indexOf('{/snippet}', source.indexOf('{#snippet scanNow()}'))
);

describe('the first read', () => {
	it('recommends the face models beside the Scan now press, linking to the switch', () => {
		expect(scanNow).toContain("scanEverything('now')");
		expect(scanNow).not.toContain('faces.download');
		expect(source).toMatch(/const FACES_KEY = 'faces\.enabled';/);
	});

	it('links the switch where it is turned on, not the Faces pane that only points there', () => {
		expect(scanNow).toMatch(
			/<SettingLink section="tasks" setting=\{FACES_KEY\}\s*>\s*Settings > Tasks and Activity > Import tasks\s*<\/SettingLink/
		);
		expect(scanNow).not.toMatch(/<SettingLink section="faces" setting=\{FACES_KEY\}/);
	});

	it('links quiet hours where they are set', () => {
		expect(scanNow).toMatch(
			/<SettingLink section="tasks" setting="tasks\.quiet-hours"\s*>\s*Settings > Tasks and Activity\s*<\/SettingLink/
		);
	});

	it('reads the switch again when a setting moves, so the sentence goes once faces are on', () => {
		expect(source).toMatch(
			/whenChanged\(settingChanges, \(\) => \{\s*if \(session\.isAdmin\) void readFaces\(\);\s*\}\);/
		);
	});

	it('says it only while faces are off', () => {
		const at = scanNow.indexOf('<SettingLink section="tasks" setting={FACES_KEY}');
		const guard = scanNow.lastIndexOf('{#if', at);
		expect(scanNow.slice(guard, at)).toMatch(/^\{#if facesOn === false\}/);
	});
});
