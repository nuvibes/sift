/* App History's three filters are one line of choosers over the list, not three settings rows. */
import { expect, it } from 'vitest';

import source from './Ledger.svelte?raw';
import { COPY } from './Ledger.search';

const markup = source.slice(source.indexOf('</script>'), source.indexOf('<style>'));
const style = source.slice(source.indexOf('<style>'));
const filters = markup.slice(markup.indexOf('<div class="filters"'));
const bar = filters.slice(0, filters.indexOf('</div>\n'));

it('draws Type, Action and Show as one line of choosers, no settings row among them', () => {
	expect(markup).not.toContain('<LabelledRow');
	expect(bar.match(/\{@render chooser\(/g) ?? []).toHaveLength(3);
	expect(style).toMatch(/\.filters \{[^}]*display: flex;[^}]*flex-wrap: wrap;/);
});

it('keeps the addresses the narrowed doors land on, and says each help on the hover', () => {
	// Written out on the element, where the settings search's gate reads each address.
	expect(bar).toContain('<span id="activity.runs">');
	expect(bar).toContain('<span id="activity.decisions">');
	for (const said of ['type', 'action', 'show']) {
		expect(bar).toContain(`<Tooltip label={COPY.${said}.help}>`);
	}
	// "Everything, or only the decisions, each with its Undo" still reaches the reader.
	expect(COPY.show.help).toContain('only decisions you can undo');
});
