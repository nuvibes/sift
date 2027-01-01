<script lang="ts">
	import ChipView from '$lib/components/common/Chip.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import type { TabChoice } from '$lib/components/common/Tabs.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { availability } from '$lib/jobs/semantic-runs.svelte';
	import { prepareByLook } from '$lib/search/semantic.svelte';
	import { SMART_SEARCH_PANE, whyGreyed } from '$lib/search/why-greyed';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { session } from '$lib/shell/session.svelte';
	import { screenBar } from './screen-bar.svelte';
	import SearchSuggestions from '$lib/components/shell/SearchSuggestions.svelte';
	import { addressWith } from './wall-words';
	import { leaves as leavesFor, pageFor, placeOf } from './search-places';
	import { SMART_SEARCH_HINT } from '$lib/tips/hints';
	import { matches, shortcut } from '$lib/shell/shortcuts';
	import {
		chipPrefixLength,
		chipText,
		chipValueText,
		chipsFromParsed,
		dropToken,
		parseQuery,
		quoted,
		readAddress,
		addressQuery,
		sameChip,
		searchBox,
		serialise,
		type Chip,
		type Remembered,
		type Row
	} from '$lib/search/search.svelte';

	interface Props {
		exclusive?: boolean;
	}

	let { exclusive = false }: Props = $props();

	const me = Symbol('search-box');

	$effect(() => {
		if (!exclusive) return;
		searchBox.claim(me);
		return () => searchBox.release(me);
	});

	let input = $state<HTMLInputElement | null>(null);
	let focused = $state(false);

	let chips = $state<Chip[]>([]);
	let typed = $state('');

	let pending = $state<string | null>(null);

	let leading = $state('');

	const whole = $derived(
		serialise(chips, pending ? `${leading ? `${leading} ` : ''}${pending}:${typed}` : typed)
	);

	const typedStartsAt = $derived(
		chipPrefixLength(chips) +
			(leading ? leading.length + 1 : 0) +
			(pending ? pending.length + 1 : 0)
	);

	function forgetWhatIsTyped(): void {
		chips = [];
		pending = null;
		leading = '';
		typed = '';
	}

	function releaseLeading(): string {
		const held = leading;
		leading = '';
		return held;
	}

	let followed = $state<string | null>(null);

	$effect(() => {
		const asked = addressQuery(page.url.searchParams, screenBar.ownBox);
		const what = readAddress(
			asked,
			untrack(() => followed),
			untrack(() => whole)
		);
		if (what === 'ignore') return;
		followed = asked;
		if (what === 'record') return;
		void untrack(async () => {
			const parsed = await parseQuery(asked);
			if (followed !== asked) return;
			const split = chipsFromParsed(parsed);
			chips = split.chips;
			typed = split.text;
			pending = null;
		});
	});

	async function chipWhatIsTyped(): Promise<void> {
		if (pending !== null) return;
		const query = whole.trim();
		if (!query) return;

		const parsed = await parseQuery(query);
		if (pending !== null || whole.trim() !== query) return;
		const split = chipsFromParsed(parsed);
		if (split.chips.length === 0) return;
		if (serialise(split.chips, split.text).trim() !== query) return;
		if (
			split.chips.length === chips.length &&
			split.chips.every((chip, at) => sameChip(chip, chips[at]))
		) {
			return;
		}

		chips = split.chips;
		typed = split.text;
		await tick();
		const end = input?.value.length ?? 0;
		input?.setSelectionRange(end, end);
	}

	const showing = $derived(searchBox.open && searchBox.rows.length > 0 && searchBox.ownedBy(me));

	const typing = $derived.by(() => {
		const from = nameSpan(searchBox.suggestions);
		if (from === null) return '';
		return searchBox.suggestions.for_query.slice(from).trim().replace(/^["']/, '');
	});

	function nameSpan(offered: typeof searchBox.suggestions): number | null | undefined {
		return offered.matched_from ?? offered.replace_from;
	}

	const leaves = (row: Row): boolean => leavesFor(row, searchBox.suggestions.token);

	function addChip(chip: Chip, from: number) {
		if (!chips.some((each) => sameChip(each, chip))) chips = [...chips, chip];
		const at = from - chipPrefixLength(chips.slice(0, -1));
		typed = at >= 0 && at <= typed.length ? typed.slice(0, at) : '';
	}

	const JOIN = 'or';

	function endsWithJoin(text: string): boolean {
		const words = text.trim().split(/\s+/);
		return words[words.length - 1].toLowerCase() === JOIN;
	}

	function writeAndReparse(before: string, field: string, value: string) {
		typed = `${before}${field}:${quoted(value)}`;
		void chipWhatIsTyped();
	}

	function removeChip(at: number) {
		chips = chips.filter((_, index) => index !== at);
		searchBox.suggest(whole);
		input?.focus();
	}

	function dropPending() {
		pending = null;
		const held = releaseLeading();
		typed = held ? `${held} ` : '';
		searchBox.suggest(whole);
		input?.focus();
	}

	async function unchipLast() {
		const last = chips[chips.length - 1];
		if (last === undefined) return;
		chips = chips.slice(0, -1);
		if (last.simple === false) {
			pending = null;
			typed = chipText(last);
		} else {
			pending = last.field;
			typed = chipValueText(last);
		}
		searchBox.suggest(whole);
		await tick();
		input?.focus();
		const end = input?.value.length ?? 0;
		input?.setSelectionRange(end, end);
	}

	const MEANING = 'meaning';
	const BY_MEANING_SORT = 'similarity';

	const canAskByMeaning = $derived(!availability.why);
	const greyed = $derived.by(() => {
		if (!availability.why) return undefined;
		const { why, setting } = whyGreyed(availability.why, session.isAdmin);
		if (!setting) return { why };
		return {
			why,
			onpress: () => {
				searchBox.dismiss();
				openSettings(SMART_SEARCH_PANE, setting);
			}
		};
	});

	const MODES: readonly TabChoice[] = $derived([
		{
			id: 'meaning',
			label: 'Smart Search',
			icon: 'auto_awesome',
			wave: true,
			hint: SMART_SEARCH_HINT,
			shortcut: 'search.byMeaning',
			greyed
		},
		{
			id: 'words',
			label: 'Search',
			icon: 'search',
			shortcut: canAskByMeaning ? 'search.forWords' : undefined
		}
	]);
	const byMeaning = $derived(
		canAskByMeaning &&
			(page.url.searchParams.get(MEANING) === '1' ||
				page.url.searchParams.get('sort') === BY_MEANING_SORT)
	);

	onMount(() => {
		void availability.load();
	});

	let owedTheCaret = false;

	function takeTheCaretBack() {
		input?.focus();
		const end = input?.value.length ?? 0;
		input?.setSelectionRange(end, end);
	}

	afterNavigate(() => {
		if (!owedTheCaret) return;
		owedTheCaret = false;
		takeTheCaretBack();
	});

	$effect(() => {
		byMeaning;
		if (!owedTheCaret) return;
		untrack(() => {
			owedTheCaret = false;
			takeTheCaretBack();
		});
	});

	async function setMeaning(on: boolean) {
		if (on === byMeaning) {
			takeTheCaretBack();
			return;
		}
		if (on) prepareByLook();
		const url = new URL(page.url.href);
		if (on) url.searchParams.set(MEANING, '1');
		else url.searchParams.delete(MEANING);
		if (url.searchParams.get('sort') === BY_MEANING_SORT) url.searchParams.delete('sort');
		url.searchParams.delete('offset');
		const carried = whole.trim();
		if (carried && !screenBar.ownBox) url.searchParams.set('q', carried);
		if (carried) void searchBox.remember(carried);
		await keepingTheBox(url);
	}

	function run(query: string) {
		const url = new URL('/browse', page.url.origin);
		const carries = page.url.pathname === '/browse';
		for (const [key, value] of carries ? page.url.searchParams : []) {
			if (key !== 'q' && key !== 'offset') url.searchParams.append(key, value);
		}
		if (query.trim()) url.searchParams.set('q', query.trim());
		void searchBox.remember(query);
		searchBox.dismiss();
		void goto(url);
	}

	function submit(event: Event) {
		event.preventDefault();
		if (searchBox.highlighted >= 0) {
			choose(searchBox.rows[searchBox.highlighted]);
			return;
		}
		run(whole);
	}

	function choose(row: Row | undefined, asFilter = false) {
		if (row === undefined) return;

		if (row.kind === 'more') {
			searchBox.showMore(row.group);
			return;
		}

		if (row.kind === 'text') {
			searchBox.dismiss();
			run(whole);
			return;
		}

		const picked = asFilter ? null : placeOf(row, searchBox.suggestions.token);
		const destination = picked === null ? null : pageFor(picked);
		if (picked !== null && destination !== null) {
			void searchBox.rememberPick(picked);
			searchBox.dismiss();
			forgetWhatIsTyped();
			void goto(destination);
			return;
		}

		if (row.kind === 'recent') {
			chooseRecent(row);
			return;
		}

		const offered = searchBox.suggestions;
		if (offered.replace_from == null) return;

		if (!searchBox.describes(whole)) {
			searchBox.suggest(whole);
			return;
		}

		const into = offered.replace_from - typedStartsAt;
		const nameFrom = nameSpan(offered) ?? offered.replace_from;

		if (row.kind === 'filter') {
			pendField(row, into);
		} else if (pending !== null) {
			const field = pending;
			pending = null;
			fillPending(field, row);
		} else {
			const field = row.match.field ?? offered.token;
			if (field == null) return;

			const upTo = typed.slice(0, Math.max(0, nameFrom - typedStartsAt));
			if (upTo.trimEnd().endsWith(`-${field}:`)) {
				typed = `${upTo}${quoted(row.match.value)}`;
				void chipWhatIsTyped();
			} else if (endsWithJoin(upTo)) {
				writeAndReparse(upTo, field, row.match.value);
			} else {
				addChip({ field, value: row.match.value }, nameFrom);
			}
		}

		searchBox.highlighted = -1;
		searchBox.suggest(whole);
		input?.focus();
	}

	function chooseRecent(row: Extract<Row, { kind: 'recent' }>) {
		const back = pageFor(row.remembered);
		if (back !== null) {
			searchBox.dismiss();
			forgetWhatIsTyped();
			void goto(back);
			return;
		}
		chips = [];
		pending = null;
		leading = '';
		typed = row.remembered.subject;
		run(row.remembered.subject);
	}

	function pendField(row: Extract<Row, { kind: 'filter' }>, into: number) {
		const before = dropToken(typed, into).trim();

		if (before.endsWith('-')) {
			typed = `${before}${row.filter.field}:`;
		} else {
			if (before) leading = leading ? `${leading} ${before}` : before;
			typed = '';
			pending = row.filter.field;
		}
	}

	function fillPending(field: string, row: Extract<Row, { kind: 'match' }>) {
		const before = releaseLeading();
		if (endsWithJoin(before)) {
			writeAndReparse(`${before} `, field, row.match.value);
		} else {
			addChip({ field, value: row.match.value }, 0);
			typed = before;
		}
	}

	function onInput() {
		searchBox.open = true;
		searchBox.suggest(whole);
	}

	$effect(() => {
		const field = searchBox.suggestions.token;
		if (field == null || pending !== null) return;
		if (!searchBox.describes(whole)) return;
		const text = untrack(() => typed);
		const token = `${field}:`;
		if (!text.trimEnd().endsWith(token)) return;
		const before = text.trimEnd().slice(0, -token.length).trim();

		if (before.endsWith('-') || text.trimEnd().endsWith(`-${token}`)) return;
		untrack(() => {
			if (before) leading = leading ? `${leading} ${before}` : before;
			typed = '';
			pending = field;
		});
	});

	async function clearAll() {
		forgetWhatIsTyped();
		input?.focus();
		onInput();
		if (!addressQuery(page.url.searchParams, screenBar.ownBox)) return;
		const next = addressWith(page.url, '');
		if (next === null) return;
		followed = '';
		await keepingTheBox(next);
	}

	async function keepingTheBox(to: URL | string): Promise<void> {
		owedTheCaret = true;
		searchBox.switching = true;
		await goto(to);
		searchBox.switching = false;
		await tick();
		takeTheCaretBack();
	}

	function selectWholeQuery() {
		const all = whole;
		chips = [];
		pending = null;
		leading = '';
		typed = all;
		input?.focus();
		requestAnimationFrame(() => input?.setSelectionRange(0, all.length));
	}

	function selectsMoreThanText(event: KeyboardEvent): boolean {
		return (
			(event.key === 'a' || event.key === 'A') &&
			(event.ctrlKey || event.metaKey) &&
			!event.altKey &&
			(chips.length > 0 || pending !== null || leading !== '')
		);
	}

	function backspacesAtStart(event: KeyboardEvent): boolean {
		return (
			event.key === 'Backspace' &&
			(pending !== null || chips.length > 0) &&
			input?.selectionStart === 0 &&
			input?.selectionEnd === 0
		);
	}

	function onKey(event: KeyboardEvent) {
		if (canAskByMeaning) {
			const toMeaning = matches(event, 'search.byMeaning');
			if (toMeaning || matches(event, 'search.forWords')) {
				event.preventDefault();
				void setMeaning(toMeaning);
				return;
			}
		}

		if (selectsMoreThanText(event)) {
			event.preventDefault();
			selectWholeQuery();
			return;
		}

		if (backspacesAtStart(event)) {
			event.preventDefault();
			if (pending !== null) dropPending();
			else void unchipLast();
			return;
		}
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			if (!showing) return;
			event.preventDefault();
			searchBox.move(event.key === 'ArrowDown' ? 1 : -1);
			return;
		}
		if (event.key === 'Escape') {
			// quirk: Some browsers clear a search field on Escape
			if (showing) event.stopPropagation();
			searchBox.dismiss();
			return;
		}
		if (event.key === 'Tab' && showing && searchBox.highlighted >= 0) {
			event.preventDefault();
			choose(searchBox.rows[searchBox.highlighted]);
			return;
		}

		if (event.key === ' ') void chipWhatIsTyped();
	}

	async function removeRecent(event: Event, remembered: Remembered) {
		event.preventDefault();
		event.stopPropagation();
		try {
			await searchBox.forgetRecent(remembered);
		} catch {}
		input?.focus();
	}

	async function clearRecent(event: Event) {
		event.preventDefault();
		event.stopPropagation();
		try {
			await searchBox.clearHistory();
		} catch {}
		input?.focus();
	}

	onDestroy(() => searchBox.teardown());
</script>

<div
	class="wrap"
	class:roomy={exclusive}
	onfocusout={(event) => {
		const to = event.relatedTarget;
		if (to instanceof Node && !event.currentTarget.contains(to)) searchBox.dismiss();
	}}
>
	<form
		class="search"
		onsubmit={submit}
		role="search"
		data-tip="search"
		onfocusin={() => {
			if (!focused) availability.recheck();
			focused = true;
		}}
		onfocusout={(event) => {
			const to = event.relatedTarget as Node | null;
			focused = to !== null && event.currentTarget.contains(to);
		}}
	>
		<Scroller>
			<div class="fields" class:plain={chips.length === 0 && !pending}>
				<span class="modes">
					<Tabs
						look="segmented"
						size="panel"
						label="How to search"
						keepFocus
						tabs={MODES}
						current={byMeaning ? 'meaning' : 'words'}
						onselect={(id) => void setMeaning(id === 'meaning')}
					/>
				</span>

				{#each chips as chip, index (`${index}:${chipText(chip)}`)}
					<ChipView
						size="sm"
						shape="square"
						selected
						class="token"
						onremove={() => removeChip(index)}
						removeLabel="Remove the filter {chip.field}: {chip.value}"
					>
						{#snippet lead()}<span class="chip-field">{chip.field}:</span>{/snippet}
						{chip.value}
					</ChipView>
				{/each}

				{#if pending && leading}
					<span class="leading">{leading}</span>
				{/if}

				{#if pending}
					<ChipView
						size="sm"
						shape="square"
						selected
						class="token pending"
						onremove={dropPending}
						removeLabel="Remove the {pending} filter"
					>
						<span class="chip-field">{pending}:</span>
					</ChipView>
				{/if}

				<TextInput
					bind:element={input}
					type="search"
					name="q"
					bind:value={typed}
					oninput={onInput}
					onkeydown={onKey}
					onfocus={onInput}
					onblur={() => void chipWhatIsTyped()}
					placeholder="Search"
					aria-label="Search"
					autocomplete="off"
					spellcheck="false"
					enterkeyhint={phoneWidth.yes ? 'search' : undefined}
					autocapitalize={phoneWidth.yes ? 'none' : undefined}
					role="combobox"
					aria-expanded={showing}
					aria-controls={showing ? 'search-suggestions' : undefined}
					aria-autocomplete="list"
					aria-activedescendant={searchBox.highlighted >= 0
						? `search-suggestion-${searchBox.highlighted}`
						: undefined}
				/>

				{#if !exclusive && !focused && !whole && !searchBox.sheetOpen}
					<!-- svelte-ignore a11y_no_static_element_interactions -->
					<span
						class="shortcut"
						aria-hidden="true"
						onpointerdown={(event) => {
							event.preventDefault();
							input?.focus();
						}}
						onmousedown={(event) => event.preventDefault()}
					>
						{shortcut('app.search').shown}
					</span>
				{/if}
				{#if whole}
					<Pressable
						class="field-clear"
						pad="sm"
						feedback="none"
						radius="sm"
						onclick={clearAll}
						aria-label="Clear the search"
					>
						<Icon name="close" size={16} />
					</Pressable>
				{/if}
			</div>
		</Scroller>
	</form>

	<SearchSuggestions
		wide={!exclusive}
		{showing}
		{typing}
		{leaves}
		onchoose={(row) => choose(row)}
		onfilter={phoneWidth.yes ? (row) => choose(row, true) : undefined}
		onremoverecent={(event, remembered) => void removeRecent(event, remembered)}
		onclearrecent={(event) => void clearRecent(event)}
	/>
</div>

<svelte:window
	onpointerdown={(event) => {
		const box = input?.closest('.wrap');
		if (!box || !event.composedPath().includes(box)) searchBox.dismiss();
	}}
	onclick={(event) => {
		if (event.detail !== 0 || !(event.target instanceof Node)) return;
		if (!input?.closest('.wrap')?.contains(event.target)) searchBox.dismiss();
	}}
/>

<style>
	.modes {
		display: flex;
		flex: none;
		margin-inline-start: var(--space-1);
	}

	.search .modes :global(.segmented .track) {
		background: transparent;
	}

	.search :global(.shortcut) {
		display: grid;
		place-items: center;
		flex: none;
		block-size: var(--inner-box);
		min-block-size: 0;
		padding-inline: var(--space-2);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-sm);
		background: var(--sift-surface-4);
		color: var(--sift-ink);
		font: var(--text-micro);
		white-space: nowrap;
		user-select: none;
		cursor: text;
	}

	.wrap {
		position: relative;
		inline-size: 100%;
		max-width: var(--search-width);
	}

	.wrap.roomy {
		max-width: none;
	}

	.search {
		display: grid;
		/* quirk: CSS containment makes a stacking context, which traps the z-index of anything inside it */
		container: search-field / inline-size;
		grid-template-rows: minmax(0, auto);
		min-block-size: var(--control-height);
		padding-block: var(--space-1);
		padding-inline: var(--space-2);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		border: 1px solid var(--border);
		color: var(--sift-ink-3);
	}

	.search.search :global(.scroll-root) {
		max-block-size: 76px;
	}

	.fields {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-2);
		min-block-size: var(--inner-box);
	}

	.fields.plain {
		flex-wrap: nowrap;
	}

	.search .fields.plain :global(.text-input) {
		min-inline-size: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.fields {
			flex-wrap: nowrap;
		}

		.search :global(.text-input) {
			flex: 1 1 0;
			min-inline-size: 0;
		}
	}

	@container search-field (max-width: 268px) {
		.search :global(.shortcut) {
			display: none;
		}
	}

	.search:focus-within {
		border-color: transparent;
		box-shadow: var(--focus-ring);
	}

	.chip-field {
		opacity: 0.75;
	}

	.search :global(.token) {
		flex: none;
		max-inline-size: 220px;
	}

	.search :global(.pending) {
		border: 1px dashed var(--sift-accent);
	}

	.search :global(.pending .chip-field) {
		opacity: 1;
	}
	.leading {
		flex: none;
		color: var(--foreground);
		font: var(--text-body);
		white-space: nowrap;
	}

	.search :global(.text-input) {
		flex: 1;
		min-width: 8ch;
		border: 0;
		background: none;
		outline: none;
	}

	.search :global(.text-input:focus-visible) {
		box-shadow: none;
	}

	.search :global(.text-input::placeholder) {
		color: var(--sift-ink-3);
	}
</style>
