<script lang="ts">
	import { goto } from '$app/navigation';
	import { readStored, writeStored } from '$lib/shell/remembered.svelte';
	import { page } from '$app/state';
	import type { CheckState } from '$lib/components/common/Checkbox.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import FacetPanel from '$lib/components/shell/FacetPanel.svelte';
	import SavedFilters from './SavedFilters.svelte';
	import { OpeningFilter, wallOf } from './opening-filter.svelte';
	import KeepFilter from '$lib/components/shell/KeepFilter.svelte';
	import KeepTheBar from './KeepTheBar.svelte';
	import { chipsPlace } from './chips-place.svelte';
	import BarDrawers from '$lib/components/shell/BarDrawers.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { FILTER_CHIP, sentenceOf } from '$lib/tips/hints';
	import { ratingScale } from '$lib/library/rating.svelte';
	import { asAQuestion, savedSearches } from '$lib/search/saved-searches.svelte';
	import {
		FIELDS,
		chipLabel,
		parseQuery,
		rowFor,
		ruleText,
		type ParsedClause,
		type ParsedQuery,
		type Rule
	} from '$lib/search/search.svelte';
	import { untrack } from 'svelte';
	import {
		FILTERS_PANEL,
		PHONE_SHEET,
		ableTo,
		ordersOffered,
		screenBar,
		type Narrowing
	} from './screen-bar.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { filterStrip } from './filter-strip.svelte';
	import {
		FILING_PARAMETERS,
		facetKeys,
		picksAreRepeated,
		facetLabel,
		facetValueLabel,
		type FilingParameter
	} from './facet-labels';
	import {
		ChipNames,
		ChipOrder,
		addressNarrowing,
		asCounted,
		asQuery,
		withItsOwn,
		flip,
		latest,
		keptOnNow,
		keptOnThisScreen,
		opposite,
		PendingPicks,
		placed,
		sides
	} from './filter-bar.svelte';
	import { countsAhead, facetCounts } from './facet-counts.svelte';
	import { partsOf, taken, written } from '$lib/search/query-parts';
	import { filtersIn, ownFilter } from './filter-limit';
	import FilterChip from './FilterChip.svelte';
	import ClauseEditor from './ClauseEditor.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { emptyWallSays, WORDS } from './wall-words';
	import { NOUNS, cardsSaid } from './filter-types';
	import ScreenMenus from './ScreenMenus.svelte';
	import { stage } from './stage.svelte';
	import { keptClear, panelPlace } from './kept-clear.svelte';

	const USERNAME = 'username';

	const tools = $derived(screenBar.tools);
	const query = $derived(tools.query ?? {});

	const subject = $derived(tools.subject ?? 'asset');

	const filterNames = $derived<readonly string[]>(
		subject === 'asset' ? (FIELDS as readonly string[]) : facetKeys(subject)
	);

	const address = addressNarrowing(
		() => page.url,
		(to) => goto(to, { reset: false })
	);

	const keptDraft: Narrowing = {
		read: () => new URLSearchParams(savedSearches.editing?.draft ?? ''),
		write: (next) => {
			const open = savedSearches.editing;
			if (open) savedSearches.editing = { ...open, draft: next.toString() };
		}
	};

	const onScreen = $derived<Narrowing>(tools.narrowing ?? address);
	const describing = $derived<Narrowing>(
		onScreen.choose ? { ...onScreen, write: onScreen.choose } : onScreen
	);

	const editingHere = $derived(
		savedSearches.editing?.kind === subject ? savedSearches.editing : null
	);

	const narrowing = $derived<Narrowing>(editingHere !== null ? keptDraft : onScreen);

	$effect(() => {
		screenBar.drafting(editingHere !== null);
	});
	$effect(() => () => screenBar.drafting(false));

	const chipsPoint = $derived(tools.narrowing?.pointing);
	const columnsPoint = $derived(editingHere === null ? tools.narrowing?.pointing : undefined);

	const onTheAddress = $derived(tools.narrowing === undefined);

	const onNarrowing = $derived(asQuery(narrowing.read()));
	const itsOwn = $derived(editingHere === null && onTheAddress ? query : {});
	const panelQuery = $derived(
		subject === 'asset'
			? { ...onNarrowing, ...ownFilter(itsOwn, onNarrowing) }
			: asCounted(subject, { ...onNarrowing, ...itsOwn })
	);

	const targetWithin = $derived(asQuery(narrowing.within?.() ?? new URLSearchParams()));
	const panelWithin = $derived(subject === 'asset' ? { ...itsOwn, ...targetWithin } : targetWithin);

	const named = $derived(
		[...describing.read().entries()].filter(([name]) => filterNames.includes(name) && name !== 'q')
	);

	const order = new ChipOrder();
	const chips = $derived(
		order.lay(
			named,
			([name, value]) => ({ field: name, values: taken(value).values }),
			(field, value) => (opposite(subject, field, value) === undefined ? value : 'any|none')
		)
	);

	let parsed = $state<ParsedQuery>({ text: '', clauses: [], terms: {}, problems: [], filters: 0 });

	$effect(() => {
		const asked = describing.read().get('q') ?? '';
		let current = true;
		void (async () => {
			const answer = await parseQuery(asked);
			if (current) parsed = answer;
		})();
		return () => {
			current = false;
		};
	});

	let draftTyped = $state(0);
	$effect(() => {
		const asked = editingHere === null ? '' : (keptDraft.read().get('q') ?? '');
		let current = true;
		void parseQuery(asked).then((answer) => {
			if (current) draftTyped = answer.filters ?? 0;
		});
		return () => {
			current = false;
		};
	});

	const carried = $derived.by(() => {
		const typed = editingHere === null ? (parsed.filters ?? 0) : draftTyped;
		return filtersIn(asQuery(latest(narrowing)), typed) + filtersIn(targetWithin, 0);
	});

	function problemFor(clause: ParsedQuery['clauses'][number]): string | undefined {
		return parsed.problems?.find(
			(one) => one.field === clause.field && clause.values.includes(one.value)
		)?.reason;
	}

	function queryFrom(clauses: string[], text: string): string {
		return [...clauses, text].filter(Boolean).join(' ').trim();
	}

	function ask(next: string) {
		const wanted = latest(describing);
		const asked = ratingScale.storedQuery(next);
		if (asked) wanted.set('q', asked);
		else wanted.delete('q');
		editing = null;
		describing.write(wanted);
	}

	const ownWords = $derived(
		tools.words && tools.words !== WORDS ? (describing.read().get(tools.words) ?? '').trim() : ''
	);

	function dropOwnWords() {
		if (!tools.words) return;
		const next = latest(describing);
		next.delete(tools.words);
		describing.write(next);
	}

	const fieldHoldsWords = $derived(subject !== 'asset');
	const barWords = $derived(fieldHoldsWords ? '' : parsed.text);

	function dropText() {
		ask(
			queryFrom(
				parsed.clauses.map((clause) => clause.query),
				''
			)
		);
	}

	function dropClause(at: number) {
		ask(
			queryFrom(
				parsed.clauses.filter((_, index) => index !== at).map((clause) => clause.query),
				parsed.text
			)
		);
	}

	function replaceClause(at: number, written: string) {
		if (!written) {
			dropClause(at);
			return;
		}
		ask(
			queryFrom(
				parsed.clauses.map((clause, index) => (index === at ? written : clause.query)),
				parsed.text
			)
		);
	}

	function flipValue(where: Narrowing, name: string, value: string) {
		flip(subject, name, value, where);
	}

	function dropValue(where: Narrowing, name: string, value: string) {
		pick(name, value, 'off', where);
	}

	function switchMatch(where: Narrowing, name: string, value: string) {
		const held = taken(value);
		const next = latest(where);
		const kept = next
			.getAll(name)
			.map((each) => (each === value ? written({ ...held, all: !held.all }) : each));
		where.write(placed(next, name, kept));
	}

	function clearAll() {
		const wanted = latest(describing);
		for (const name of [...wanted.keys()]) {
			if (!(fieldHoldsWords && name === WORDS)) wanted.delete(name);
		}
		describing.write(wanted);
	}

	$effect(() => {
		screenBar.clearAll = clearAll;
		return () => {
			screenBar.clearAll = null;
		};
	});

	const narrowedToUsername = $derived.by(() => {
		if (subject !== 'asset') return null;
		const id = describing.read().get(USERNAME);
		if (!id) return null;
		const known = tools.username?.id === id ? tools.username : null;
		return {
			label: known
				? known.site
					? `@${known.username} on ${known.site}`
					: `@${known.username}`
				: 'a username',
			href: known?.person_id ? `/people/${encodeURIComponent(known.person_id)}` : undefined
		};
	});

	function dropUsername() {
		const next = latest(describing);
		next.delete(USERNAME);
		describing.write(next);
	}

	const names = new ChipNames({
		subject: () => subject,
		describing: () => describing,
		named: () => named,
		clauses: () => parsed.clauses
	});

	function dropFiling(parameter: FilingParameter, value: string) {
		const next = latest(describing);
		const kept = next.getAll(parameter).filter((one) => one !== value);
		describing.write(placed(next, parameter, kept));
	}

	const howMany = $derived(
		chips.length +
			parsed.clauses.length +
			names.filingChips.length +
			[barWords, ownWords, narrowedToUsername].filter(Boolean).length
	);
	const anything = $derived(howMany > 0);

	const emptySaid = $derived.by(() => {
		if (tools.count !== 0 || editingHere !== null) return '';
		const words = (parsed.text || ownWords || (describing.read().get(WORDS) ?? '')).trim();
		const filtered =
			named.length + parsed.clauses.length + names.filings.length > 0 ||
			narrowedToUsername !== null;
		return emptyWallSays(NOUNS[subject], words, filtered, '');
	});

	const keptNames = $derived<readonly string[]>(
		subject === 'asset' ? [...filterNames, USERNAME, ...FILING_PARAMETERS] : filterNames
	);

	const PANEL_KEY = 'sift.filters.panel';

	const panelOpen = $derived(screenBar.open === FILTERS_PANEL);

	$effect(() => {
		if (phoneWidth.yes) return panelOpen ? screenBar.close() : undefined;
		if (untrack(() => screenBar.open) === null && reachable && readStored(PANEL_KEY) === 'open') {
			screenBar.show(FILTERS_PANEL);
		}
	});

	$effect(() => {
		if (phoneWidth.yes || !ableTo(tools.filterable)) return;
		const open = panelOpen;
		writeStored(PANEL_KEY, open ? 'open' : 'shut');
	});

	const reachable = $derived(ableTo(tools.filterable));

	const panels = $derived(tools.panels ?? []);
	const openPanel = $derived(panels.find((one) => one.id === screenBar.open) ?? null);

	const showing = $derived.by(() => {
		if (screenBar.open === FILTERS_PANEL) return ableTo(tools.filterable) ? FILTERS_PANEL : null;
		return openPanel?.id ?? null;
	});
	const trailing = $derived(panels.filter((one) => !one.lead && !one.atTheTop));

	let row = $state<HTMLElement | null>(null);
	let place = $state<{ clear: number; room: number } | null>(null);
	$effect(() => {
		const title = keptClear.row;
		if (showing === null || row === null) return;
		const bar = row;
		const measure = () => {
			place = panelPlace(bar, title);
		};
		measure();
		const watching = new ResizeObserver(measure);
		watching.observe(bar);
		const screen = bar.closest('.screen-box');
		if (screen) watching.observe(screen);
		if (title) watching.observe(title);
		window.addEventListener('resize', measure);
		return () => {
			watching.disconnect();
			window.removeEventListener('resize', measure);
		};
	});

	const sheetOpen = $derived(phoneWidth.yes && screenBar.open === PHONE_SHEET);
	let sheetFacet = $state<string | null>(null);
	$effect(() => {
		if (sheetOpen) sheetFacet = null;
	});
	const phoneOrders = $derived(ordersOffered(tools.sorts));
	const phoneOrder = $derived(tools.sort ?? phoneOrders[0]?.value);

	const menusHere = $derived(stage.filling);

	const besides = $derived(trailing.length > 0 || !!tools.extra || menusHere);
	const chipsGo = chipsPlace(() => ({ anything, panelOpen, reachable, besides }));
	const drawn = $derived(chipsGo.at === 'bar');
	const nothing = $derived(!drawn && !besides);
	$effect(() => {
		filterStrip.row = nothing ? null : chipsRow;
		return () => (filterStrip.row = null);
	});

	function chosenIn(facet: string): string[] {
		const { included, excluded } = sides(facet, narrowing);
		return [...included.values, ...excluded.values];
	}

	const full = $derived(
		subject === 'asset' && facetCounts.most !== null && carried >= facetCounts.most
	);
	const picks = new PendingPicks(() => ({ subject, narrowing, path: page.url.pathname, full }));
	countsAhead(() => (editingHere === null ? { query: panelQuery, within: panelWithin } : null));
	function stanceOf(facet: string, value: string, where: Narrowing = narrowing): CheckState {
		return picks.stance(facet, value, where);
	}

	function pick(facet: string, value: string, next?: CheckState, where: Narrowing = narrowing) {
		picks.pick(facet, value, next, where);
	}

	function setWhole(facet: string, value: string) {
		const next = latest(narrowing);
		next.delete(facet);
		if (value) next.set(facet, value);
		narrowing.write(next);
	}

	let naming = $state(false);

	const query_now = $derived(withItsOwn(asQuery(describing.read()), onTheAddress ? query : {}));

	const editingFields = $derived.by(() => {
		const open = editingHere;
		if (open === null) return [];
		const kept = savedSearches.items.find((one) => one.id === open.id);
		return kept ? partsOf(kept.query, filterNames).map((part) => part.field) : [];
	});

	const wall = $derived(wallOf(page.url.pathname, tools));

	const appliedKept = $derived(
		savedSearches.loaded
			? keptOnNow(savedSearches.on(subject), describing.read(), {
					names: keptNames,
					words: fieldHoldsWords ? [] : [WORDS, tools.words ?? WORDS],
					wall
				})
			: null
	);

	$effect(() => {
		screenBar.keptInForce = appliedKept?.id ?? null;
		screenBar.filtersOn = anything ? { count: howMany, saved: appliedKept?.name ?? null } : null;
		return () => {
			screenBar.keptInForce = null;
			screenBar.filtersOn = null;
		};
	});

	function applyKept(query: string) {
		const asked = new URLSearchParams(asAQuestion(query));
		if (tools.narrowing !== undefined) {
			(tools.narrowing.choose ?? tools.narrowing.write)(asked);
			return;
		}
		describing.write(keptOnThisScreen(latest(describing), asked, keptNames));
		screenBar.close();
	}

	const opening = new OpeningFilter(applyKept);
	$effect(() => {
		opening.seen({
			path: page.url.pathname,
			wall,
			filtered: partsOf(describing.read().toString(), keptNames).length > 0
		});
	});

	let editing = $state<number | null>(null);
	let draft = $state<Rule | null>(null);

	function edit(at: number, clause: ParsedClause) {
		const row = rowFor(clause);
		if (row === null) return;
		editing = editing === at ? null : at;
		draft = editing === null ? null : { ...row };
	}

	function applyEdit(at: number) {
		if (draft === null) return;
		replaceClause(at, ruleText(draft));
	}

	function excludes(clause: ParsedClause): boolean {
		return clause.negated || clause.present === false;
	}
</script>

{#snippet facetPanel()}
	{#snippet savedFoot()}
		{#if phoneWidth.yes && anything && editingHere === null}
			<Button tone="secondary" icon="add" onclick={() => (naming = true)}>
				Add to saved filters
			</Button>
		{/if}
		<SavedFilters
			current={describing.read().toString()}
			inForce={appliedKept?.id ?? null}
			kind={subject}
			{wall}
			fields={filterNames}
			onapply={applyKept}
			onflip={(field, value) => flipValue(keptDraft, field, value)}
			ondrop={(field, value) => dropValue(keptDraft, field, value)}
			onswitchmatch={picksAreRepeated(subject)
				? undefined
				: (field, value) => switchMatch(keptDraft, field, value)}
			editable
		/>
	{/snippet}
	<FacetPanel
		{subject}
		head={tools.narrowingLead}
		bind:opened={sheetFacet}
		said={(facet, value) =>
			facet === 'in' ? names.folderSaid(value) : facetValueLabel(facet, value)}
		kept={{ count: savedSearches.on(subject).length, editing: editingHere !== null }}
		query={panelQuery}
		onpick={pick}
		onset={setWhole}
		stance={stanceOf}
		chosen={chosenIn}
		lead={editingFields}
		total={tools.count}
		foot={savedFoot}
		picks={chipsGo.at === 'panel' ? picksRow : undefined}
		pointing={columnsPoint}
		within={panelWithin}
		{carried}
		none={emptySaid}
		fixed={tools.fixed}
	/>
{/snippet}

{#snippet inForce(live: boolean)}
	{#if narrowedToUsername}
		<FilterChip
			field="username"
			values={[narrowedToUsername.label]}
			href={live ? narrowedToUsername.href : undefined}
			onremove={live ? dropUsername : undefined}
		/>
	{/if}

	{#each names.filingChips as one (`${one.parameter} ${one.value}`)}
		<FilterChip
			field={one.parameter}
			shown={one.shown}
			values={[one.label]}
			href={live ? one.href : undefined}
			onremove={live ? () => dropFiling(one.parameter, one.value) : undefined}
		/>
	{/each}

	{#if appliedKept}
		<Chip
			icon="filter_alt"
			onremove={live ? clearAll : undefined}
			removeLabel="Clear the saved filter {appliedKept.name}"
		>
			{appliedKept.name}
		</Chip>
	{/if}

	{#each chips as entry (entry.key)}
		{@const name = entry.field}
		{@const one = entry.value}
		{@const value = entry.from[1]}
		{@const held = taken(value)}
		{@const thingVerbs = live
			? (tools.chipVerbs?.(name, one, facetValueLabel(name, one)) ?? [])
			: []}
		{#snippet chip()}
			<FilterChip
				field={name}
				shown={subject === 'asset' ? null : facetLabel(name, subject)}
				values={[name === 'in' ? names.folderSaid(one) : one]}
				of={held.values.length}
				all={held.all}
				excluded={held.excluded}
				onselect={live ? () => flipValue(describing, name, one) : undefined}
				onremove={live ? () => dropValue(describing, name, one) : undefined}
				onswitch={!live || picksAreRepeated(subject)
					? undefined
					: () => switchMatch(describing, name, value)}
			/>
		{/snippet}
		{#if thingVerbs.length > 0}
			<ContextMenu label="Actions for {facetValueLabel(name, one)}">
				{@render chip()}
				{#snippet items()}
					<VerbMenuItems ids={[one]} subjectId={one} verbs={menuVerbs(thingVerbs)} />
				{/snippet}
			</ContextMenu>
		{:else}
			{@render chip()}
		{/if}
	{/each}

	{#each parsed.clauses as clause, at (`${at}:${clause.query}`)}
		{@const editable = rowFor(clause) !== null}
		{#snippet clauseChip()}
			<FilterChip
				field={clause.field}
				values={clause.present !== null ? [chipLabel(clause)] : clause.values}
				all={clause.present === null && clause.match !== 'any'}
				excluded={excludes(clause)}
				struck={clause.negated}
				problem={problemFor(clause)}
				onselect={live && editable ? () => edit(at, clause) : undefined}
				onremove={live ? () => dropClause(at) : undefined}
			/>
		{/snippet}
		{#if problemFor(clause)}
			<Hint
				heading={clause.field ?? FILTER_CHIP}
				sentence={sentenceOf(problemFor(clause) ?? '')}
				placement="bottom"
			>
				{@render clauseChip()}
			</Hint>
		{:else}
			{@render clauseChip()}
		{/if}

		{#if live && editing === at && draft !== null}
			<div>
				<ClauseEditor bind:rule={draft} onapply={() => applyEdit(at)} />
			</div>
		{/if}
	{/each}

	{#if barWords}
		<Chip
			tone="quiet"
			onremove={live ? dropText : undefined}
			removeLabel="Remove the words {barWords}"
		>
			{#snippet lead()}<span class="field">words:</span>{/snippet}
			{barWords}
		</Chip>
	{/if}
	{#if ownWords}
		<Chip
			tone="quiet"
			onremove={live ? dropOwnWords : undefined}
			removeLabel="Remove the words {ownWords}"
		>
			{#snippet lead()}<span class="field">words:</span>{/snippet}
			{ownWords}
		</Chip>
	{/if}
{/snippet}

{#snippet chosen()}
	<span {...chipsPoint} class="narrows">
		{@render inForce(true)}

		{#if !phoneWidth.yes}{@render clearing()}{/if}
	</span>
{/snippet}

{#snippet clearing()}
	<Button tone="quiet" onclick={clearAll}>Clear all</Button>
{/snippet}

{#snippet keeping(across = false)}
	<KeepTheBar
		pin={reachable ? chipsGo.pin : null}
		onsave={anything ? () => (naming = true) : undefined}
		{across}
	/>
{/snippet}

{#snippet picksRow()}
	<div class="filters">
		<Scroller>
			<div class="narrowed" class:editing={editing !== null}>{@render chosen()}</div>
		</Scroller>
	</div>
	<div class="tools">{@render keeping(true)}</div>
{/snippet}

{#snippet chipsRow()}
	<div class="bar-fold" class:folded={nothing} inert={nothing || undefined}>
		<div class="bar-clip">
			<div class="bar" class:nothing class:quiet={tools.quiet} class:handed={menusHere}>
				{#if menusHere}
					<ScreenMenus />
				{/if}

				{#if ableTo(tools.filterable) || named.length > 0}
					<div class="filters">
						<Scroller horizontal={phoneWidth.yes}>
							<div class="narrowed" class:editing={editing !== null}>
								{#if tools.narrowingName}
									<Chip icon="filter_alt">{tools.narrowingName}</Chip>
								{/if}

								{@render tools.besideTheName?.()}

								{#if drawn}{@render chosen()}{/if}
							</div>
						</Scroller>
					</div>
				{/if}

				<div class="tools">
					{#each trailing as one (one.id)}
						<Tooltip label={one.label}>
							<Button
								tone="ghost"
								icon={one.icon}
								aria-label={one.label}
								pressed={screenBar.open === one.id}
								onclick={() => screenBar.toggle(one.id)}
							/>
						</Tooltip>
					{/each}

					{@render tools.extra?.()}

					{#if phoneWidth.yes}
						{#if drawn}{@render clearing()}{/if}
					{:else if drawn || (panelOpen && besides)}{@render keeping()}{/if}
				</div>
			</div>
		</div>
	</div>
{/snippet}

<div
	class="bar-row"
	class:tall={reachable}
	bind:this={row}
	style:--panel-clear="{place?.clear ?? 0}px"
	style:--panel-room={place === null ? null : `${place.room}px`}
>
	{#if !(phoneWidth.sideways && filterStrip.taken)}{@render chipsRow()}{/if}

	{#snippet keptChips()}{@render inForce(false)}{/snippet}
	<KeepFilter bind:open={naming} query={query_now} {subject} chips={keptChips} />

	<BarDrawers
		{showing}
		panel={openPanel}
		facets={facetPanel}
		filterable={ableTo(tools.filterable)}
		{sheetOpen}
		inFacet={sheetFacet !== null}
		count={tools.count === undefined ? null : cardsSaid(subject, tools.count)}
		onclear={anything ? clearAll : undefined}
		orders={phoneOrders}
		order={phoneOrder}
		onsort={(next) => tools.onSort?.(next)}
	/>
</div>

<style>
	:global(.screen-box:fullscreen) .bar:not(.nothing) {
		inline-size: fit-content;
		max-inline-size: calc(100% - var(--space-8));
		margin-inline: auto;
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-xl);
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
		box-shadow: var(--elev-3);
		--sift-surface-3: var(--sift-scrim);
	}

	.bar-row {
		position: relative;
	}

	.bar-row > :global(.drawer:not([data-side])) {
		inset-block-start: calc(100% + var(--panel-clear));
	}

	.bar.quiet {
		opacity: 0;
		pointer-events: none;
	}

	.bar {
		transition: opacity var(--dur-slow) var(--ease);
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-2);
		box-sizing: content-box;
		min-block-size: var(--control-height);
		margin-inline: var(--space-6);
		margin-block: var(--space-2);
		padding-inline: var(--space-3);
		padding-block: var(--space-1);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-2);
	}

	.bar-fold {
		display: grid;
		grid-template-rows: 1fr;
		transition: grid-template-rows var(--dur-base) var(--ease);
	}

	.bar-fold.folded {
		grid-template-rows: 0fr;
	}

	.bar-clip {
		overflow: hidden;
		min-block-size: 0;
	}

	.bar-fold.folded .bar {
		translate: 0 calc(var(--space-6) * -1);
		opacity: 0;
		transition:
			translate var(--dur-base) var(--ease),
			opacity var(--dur-base) var(--ease);
	}

	.bar-fold:not(.folded) .bar:not(.quiet) {
		transition:
			translate var(--dur-slow) var(--ease-spring),
			opacity var(--dur-slow) var(--ease);
	}

	.bar-clip:has(> .bar.handed) {
		grid-row: 2;
	}

	.bar-clip:has(> .bar.handed) > .bar {
		transition: opacity var(--dur-slow) var(--ease);
	}

	:global(:root[data-motion='reduce']) .bar-fold .bar {
		translate: none;
	}

	.narrows {
		display: contents;
	}

	.filters {
		flex: 1;
		min-width: 0;
	}

	.filters.filters > :global(.scroll-root) {
		max-block-size: 33vh;
		margin: calc(-1 * var(--space-1));
	}

	.narrowed {
		padding: var(--space-1);
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.tools {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin-inline-start: auto;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.bar-row.tall {
			--drawer-height: calc(100% - var(--safe-top) - var(--space-10));
		}

		.bar {
			flex-wrap: nowrap;
			margin-inline: var(--page-pad);
			margin-block: var(--space-1);
			padding-block: 0;
		}

		.narrowed:not(.editing) {
			flex-wrap: nowrap;
			inline-size: max-content;
		}
	}

	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		:global(.frame-lead) > .bar-fold {
			flex: 999 1 18rem;
			min-inline-size: 0;
		}

		:global(.frame-lead) > .bar-fold .bar {
			box-sizing: border-box;
			margin: 0;
		}
	}

	.field {
		font: var(--text-data);
		opacity: 0.72;
	}
</style>
