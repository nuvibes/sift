/* An open library folder with nothing inside it yet, while a scan of it waits or runs. */
import { expect, it } from 'vitest';

import source from './LibraryScreen.svelte?raw';

const markup = source.slice(source.indexOf('</script>'));

it('says it is still being scanned rather than that it holds no folders', () => {
	expect(markup).toMatch(/root\.scanning \? STILL_SCANNING : NOTHING_INSIDE/);
	expect(markup).not.toMatch(/>\s*No folders inside this one\.\s*</);
});

it('brings folders in as the files of a scan arrive, through the arrivals bell', () => {
	const script = source.slice(0, source.indexOf('</script>'));
	expect(script).toMatch(
		/whenChanged\(\s*arrivals,\s*new WalkingPace\(\(\) =>\s*library\.roots\.some\(\(root\) => root\.scanning && opened\.has\(root\.id\)\)/
	);
});
