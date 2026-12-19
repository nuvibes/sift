/* A folder's own import settings are reached from Folders: each folder's menu, and the group under
 * the list. */
import { expect, it } from 'vitest';

import source from './LibraryScreen.svelte?raw';

const script = source.slice(0, source.indexOf('</script>'));
const markup = source.slice(source.indexOf('</script>'), source.indexOf('<style>'));

it("offers each library folder's menu the folder's own import settings", () => {
	const verbs = script.slice(script.indexOf('function rootVerbs('));
	const entry = verbs.slice(verbs.indexOf("id: 'import-settings'"), verbs.indexOf('});'));
	expect(entry).toContain('label: FOLDER_IMPORT.menu');
	expect(entry).toMatch(/run: \(\) => void importing\?\.editRoot\(root\.id\)/);
});

it('draws the group on Folders, bound so the menu can open a folder', () => {
	expect(markup).toMatch(/<ImportingFolders bind:this=\{importing\} \/>/);
});
