/* How the Now tab is laid out: its lists on the pane's edges, the state of every pass a pill
 * like the rows' own, and the pile strip set off from the list above with the pile's actions at
 * its end. */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';

// The screen and the summary list it draws above the queue.
const files = ['JobsScreen.svelte', 'ActivitySummary.svelte'].map((name) =>
	readFileSync(`src/lib/jobs/${name}`, 'utf8')
);
const markup = files
	.map((one) => one.slice(one.lastIndexOf('</script>'), one.indexOf('<style>')))
	.join('\n');
const style = files.map((one) => one.slice(one.indexOf('<style>'))).join('\n');

describe('the Now tab', () => {
	it('stands both lists on the pane edges, where the tabs and the strip start', () => {
		const lists = [...markup.matchAll(/<DataRows\b[\s\S]*?[^=]>\s*$/gm)].map((one) => one[0]);
		const declared = lists.filter((tag) =>
			/columns=\{[^}]*(ACTIVITY|QUEUE)_COLUMNS[^}]*\}/.test(tag)
		);
		expect(declared).toHaveLength(2);
		for (const tag of declared) expect(tag).toMatch(/\sedges[\s>]/);
	});

	it('says a pass state as a pill, the shape Done and Failed wear', () => {
		const from = markup.indexOf('{#snippet nowWord()}');
		const said = markup.slice(from, markup.indexOf('{/snippet}', from));
		// The pill inside the app's tooltip, which says the whole of words the column cuts short.
		expect(said).toMatch(/<Hint\s+heading=\{one\.now\}[^>]*shrinks\s*>\s*<Badge/);
		expect(said).toMatch(
			/sentence=\{COPY\.failedWhy\(line\.pass\.why\)\} shrinks>\s*<Button[^>]*>\s*<Badge/
		);
		expect(style).not.toMatch(/\.pass-now/);
	});

	it('sets the task list off from the groups above by the space between two groups', () => {
		/* The list's heading and Type row stand first now, so they take the group's space and
		   the strip under them is set off from them by the space inside one. */
		const head = style.slice(
			style.indexOf('.list-head {'),
			style.indexOf('}', style.indexOf('.list-head {'))
		);
		expect(head).toMatch(/margin-block-start: var\(--space-6\)/);
		const filters = style.slice(
			style.indexOf('.filters {'),
			style.indexOf('}', style.indexOf('.filters {'))
		);
		expect(filters).toMatch(/margin-block: var\(--space-4\)/);
		expect(markup.indexOf('<div class="list-head">')).toBeLessThan(
			markup.indexOf('<div class="filters">')
		);
	});

	it('puts the pile actions at the end of the strip, not alone above the list', () => {
		const strip = markup.slice(
			markup.indexOf('<div class="filters">'),
			markup.indexOf('<div id={listId}')
		);
		expect(strip.indexOf('<Tabs')).toBeGreaterThan(-1);
		expect(strip.indexOf('<MenuButton')).toBeGreaterThan(strip.indexOf('<Tabs'));
		expect(markup).not.toMatch(/<header>/);
	});

	it("says a pass's sentences on its own line spanning the row, never in Time left", () => {
		const row = markup.slice(markup.indexOf('expansion={'), markup.indexOf('expansion={') + 160);
		expect(row).toMatch(/underSaid\(line\.pass\)/);
		expect(row).toMatch(/paceLine/);
		const line = markup.slice(markup.indexOf('{#snippet paceLine()}'));
		expect(line.slice(0, line.indexOf('{/snippet}'))).toMatch(/class="pass-pace"/);
		expect(style).toMatch(/\.pass-pace \{[^}]*display: block/);
	});

	it('says an empty task list as a block: it is one list among the others on the tab', () => {
		const empty = markup.slice(markup.indexOf('COPY.list.noneOfType') - 200);
		expect(empty.slice(0, 260)).toMatch(/<Empty scope="block">/);
		expect(markup).toContain("'No tasks are running or waiting.'");
	});
});

describe('the columns heading the lists', () => {
	const summary = files[1];
	const summaryMarkup = summary.slice(summary.lastIndexOf('</script>'), summary.indexOf('<style>'));

	it('stands Library tasks over its columns, and heads Other tasks with its own', () => {
		// The heading first, then the list whose heading row names the columns.
		expect(summaryMarkup).toMatch(
			/<SectionHeading>\{COPY\.groups\.passes\}<\/SectionHeading>\s*<DataRows/
		);
		expect(summary).not.toMatch(/kind: 'group', id: 'group:passes'/);
		// Other tasks' last columns say the last run, so it says so under its own heading.
		expect(summary).toMatch(
			/id: 'group:housekeeping'[^\n]*\n[^\n]*kind: 'heads', id: 'heads:housekeeping'/
		);
		expect(summaryMarkup).toMatch(/\{COPY\.columns\.last\}/);
	});

	it('keeps where a pass is switched back on to one line', () => {
		expect(style).toMatch(/\.pass-eta :global\(a\) \{\s*white-space: nowrap;/);
	});
});

/* The browser spec (`activity-status.spec.ts`) measures it; this holds the rules it rests on. */
describe('a sentence in a narrow column', () => {
	const source = (path: string) => readFileSync(`src/lib/${path}`, 'utf8');
	const rule = (path: string, selector: string) => {
		const sheet = source(path);
		const at = sheet.indexOf(`\n\t${selector} {`);
		expect(at, `${selector} was not found`).toBeGreaterThan(-1);
		return sheet.slice(at, sheet.indexOf('}', at));
	};

	it('wraps a state on every row and card, where it was cut', () => {
		const states = [...files, source('settings-ui/TaskWhen.svelte')]
			.flatMap((one) => [...one.matchAll(/<Badge state=\{nowState\([^>]*>/g)])
			.map((one) => one[0]);
		expect(states).toHaveLength(6);
		for (const one of states) expect(one).toMatch(/ wraps \/>$/);
	});

	it('wraps what a queued run waits for, and a file name with nowhere to break', () => {
		expect(rule('jobs/JobRow.svelte', '.scheduled')).not.toContain('nowrap');
		expect(rule('jobs/JobRow.svelte', '.doing')).toContain('overflow-wrap: anywhere');
	});

	it("never hands a card's one-line rule to a row's own sentence", () => {
		const phrases = '.facts > :global(*:not(.sentence, .row-of))';
		expect(rule('settings-ui/TaskWhen.svelte', phrases)).toContain('white-space: nowrap');
		expect(source('settings-ui/TaskWhen.svelte')).not.toContain(
			'.facts > :global(*:not(.sentence))'
		);
	});
});
