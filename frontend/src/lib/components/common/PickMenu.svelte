<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PickMenu',
		category: 'composition',
		role: 'a menu row that opens out into the list of things a file can be put on',
		basis: 'bits-ui:ContextMenu',
		states: [
			'loading',
			'empty',
			'filtered',
			'nothing matches',
			'more than fit',
			'already on',
			'picked in this opening',
			'the box at the bottom'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	/* DRESSED BY: .item, .arrow, .ui-menu. `ContextMenuItem` and `ContextMenu` own the row, its */

	import { untrack, type Snippet } from 'svelte';
	import { ContextMenu } from 'bits-ui';
	import Icon from '$lib/components/Icon.svelte';
	import Empty from './Empty.svelte';
	import MarkedText from './MarkedText.svelte';
	import NarrowBox from './NarrowBox.svelte';
	import Scroller from './Scroller.svelte';
	import Skeleton from './Skeleton.svelte';
	import Avatar from './Avatar.svelte';
	import Checkbox from './Checkbox.svelte';
	import Tooltip from './Tooltip.svelte';
	import { theMenu } from './menu-portal';
	import { opensOnAPress } from './menu-touch';
	import { givesWayToARestingPointer } from './menu-resting.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import {
		noteUse,
		recallPicks,
		remembered,
		type FrequentKind,
		type Named
	} from '$lib/search/frequent.svelte';
	import { askNames, nameNow } from '$lib/entity/names-now.svelte';
	import { PARTLY_APPLIED } from './pick-labels';
	import type { OnAlready, PickAsk, PickChoice, PickLanded } from './verbs';
	import type { IconName } from '$lib/design/icons';

	type PickReply = PickLanded | void | Promise<PickLanded | void>;

	interface Props {
		label: string;
		icon: IconName;
		filled?: boolean;
		kind: FrequentKind;
		plural: string;
		ask: PickAsk;
		inline?: boolean;
		onpick: (choice: PickChoice) => PickReply;
		onunpick?: (choice: PickChoice) => PickReply;
		already?: () => Promise<Record<string, OnAlready>>;
		oncreate?: (name: string) => Promise<PickChoice | null>;
		filterAt?: 'top' | 'bottom';
		hint?: Snippet<[PickChoice]>;
		onfinished?: () => void;
	}

	let {
		label,
		icon,
		filled = false,
		kind,
		plural,
		ask,
		inline = false,
		onpick,
		onunpick,
		already,
		oncreate,
		filterAt = 'top',
		hint,
		onfinished
	}: Props = $props();

	let typed = $state('');
	let making = $state(false);
	let page = $state<PickChoice[]>([]);
	let more = $state(0);
	let loading = $state(false);
	let answered = $state(false);
	let onAlready = $state<Record<string, OnAlready>>({});
	const marking = $derived(already !== undefined && onunpick !== undefined);
	let picked = $state<string[]>([]);

	const menu = theMenu();

	let flyoutOpen = $state(false);

	let flyoutTrigger = $state<HTMLElement | null>(null);
	givesWayToARestingPointer({
		open: () => flyoutOpen,
		close: () => (flyoutOpen = false),
		trigger: () => flyoutTrigger
	});

	function stepBack(): void {
		flyoutOpen = false;
	}

	closesOnBack({ open: () => flyoutOpen, close: stepBack });

	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	const DEBOUNCE_MS = 120;

	let order = $state<readonly Named[]>([]);

	let opening = 0;

	async function fetchPage(wanted: string): Promise<void> {
		const mine = ++generation;
		loading = true;
		try {
			const answer = await ask(wanted);
			if (mine !== generation) return;
			page = answer.choices;
			more = Math.max(0, answer.more);
			answered = true;
		} catch {
			if (mine !== generation) return;
			page = [];
			more = 0;
			answered = true;
		} finally {
			if (mine === generation) loading = false;
		}
	}

	function askLater(wanted: string): void {
		clearTimeout(timer);
		timer = setTimeout(() => void fetchPage(wanted), DEBOUNCE_MS);
	}

	async function recallAlready(mine: number): Promise<void> {
		if (!already) return;
		try {
			const answer = await already();
			if (mine !== opening) return;
			onAlready = answer;
		} catch {
			if (mine !== opening) return;
			onAlready = {};
		}
	}

	function begin(): void {
		clearTimeout(timer);
		const mine = ++opening;
		typed = '';
		page = [];
		more = 0;
		answered = false;
		onAlready = {};
		picked = [];
		order = remembered(kind);
		void recallPicks().then(() => {
			if (mine !== opening) return;
			order = remembered(kind);
			void askNames(
				kind,
				order.map((one) => one.id)
			);
		});
		void fetchPage('');
		void recallAlready(mine);
	}

	function opened(open: boolean): void {
		if (!open) return;
		begin();
	}

	$effect(() => {
		if (!inline) return;
		untrack(begin);
		return () => clearTimeout(timer);
	});

	const needle = $derived(typed.trim().toLowerCase());

	const recent = $derived.by(() => {
		const onPage = new Map(page.map((one) => [one.id, one]));
		const rows: PickChoice[] = [];
		for (const one of order) {
			const known = onPage.get(one.id);
			const called = known ? known.name : nameNow(kind, one.id);
			const row = known ?? (called ? { id: one.id, name: called } : undefined);
			if (!row) continue;
			if (needle !== '' && !row.name.toLowerCase().includes(needle)) continue;
			rows.push(row);
		}
		return rows;
	});

	const rest = $derived.by(() => {
		const already = new Set(recent.map((one) => one.id));
		return page.filter((one) => !already.has(one.id));
	});

	const shown = $derived([...recent, ...rest]);
	const recentIds = $derived(new Set(recent.map((one) => one.id)));

	const canMake = $derived(
		oncreate !== undefined &&
			typed.trim() !== '' &&
			!shown.some((one) => one.name.toLowerCase() === needle)
	);

	const pressed = new Map<string, number>();

	function choose(choice: PickChoice): void {
		heldUntilClosed(put(choice));
	}

	function put(choice: PickChoice): Promise<PickLanded> {
		const before = onAlready[choice.id] ?? 'none';
		const wasPicked = picked.includes(choice.id);
		const off = marking && before === 'all';
		onAlready = { ...onAlready, [choice.id]: off ? 'none' : 'all' };
		if (!wasPicked) picked = [...picked, choice.id];
		const turn = (pressed.get(choice.id) ?? 0) + 1;
		pressed.set(choice.id, turn);
		const mine = opening;
		const reply = off ? onunpick?.(choice) : onpick(choice);
		return Promise.resolve(reply).then(
			(landed): PickLanded => {
				const said = typeof landed === 'string' ? landed : 'landed';
				if (said !== 'refused') noteUse(kind, { id: choice.id, name: choice.name });
				settle(choice.id, said, { turn, mine, before, wasPicked });
				return said;
			},
			(): PickLanded => {
				settle(choice.id, 'refused', { turn, mine, before, wasPicked });
				return 'refused';
			}
		);
	}

	let landings: Promise<PickLanded>[] = [];
	let awaitingClose = false;

	function heldUntilClosed(landing: Promise<PickLanded>): void {
		if (!onfinished) return;
		landings.push(landing);
		if (awaitingClose) return;
		awaitingClose = true;
		const finish = () => {
			const these = landings;
			landings = [];
			awaitingClose = false;
			void Promise.all(these).then((said) => {
				if (said.some((one) => one !== 'refused')) onfinished?.();
			});
		};
		if (menu.whenClosed) menu.whenClosed(finish);
		else finish();
	}

	function settle(
		id: string,
		landed: PickLanded,
		at: { turn: number; mine: number; before: OnAlready; wasPicked: boolean }
	): void {
		if (at.mine !== opening || pressed.get(id) !== at.turn) return;
		if (landed === 'landed') return;
		if (landed === 'refused') {
			if (marking) onAlready = { ...onAlready, [id]: at.before };
			if (!at.wasPicked) picked = picked.filter((one) => one !== id);
			return;
		}
		if (marking) void recallAlready(opening);
	}

	function pickAndStay(event: Event, choice: PickChoice): void {
		event.preventDefault();
		event.stopPropagation();
		choose(choice);
	}

	function stayingClick(event: MouseEvent): void {
		if (!event.shiftKey) return;
		const row = (event.target as HTMLElement | null)?.closest<HTMLElement>('[data-choice-id]');
		const choice = row ? shown.find((one) => one.id === row.dataset.choiceId) : undefined;
		if (choice) pickAndStay(event, choice);
	}

	function make(): void {
		const name = typed.trim();
		if (!oncreate || name === '' || making) return;
		making = true;
		heldUntilClosed(created(name, oncreate));
	}

	async function created(
		name: string,
		create: (name: string) => Promise<PickChoice | null>
	): Promise<PickLanded> {
		try {
			const made = await create(name);
			return made ? await put(made) : 'refused';
		} catch (failure) {
			toasts.show(
				failure instanceof ApiError && failure.detail
					? failure.detail
					: `${name} couldn't be created`,
				{ tone: 'error', failure }
			);
			return 'refused';
		} finally {
			making = false;
		}
	}

	const NAVIGATION = new Set([
		'Escape',
		'Tab',
		'ArrowUp',
		'ArrowDown',
		'ArrowLeft',
		'ArrowRight',
		'Home',
		'End',
		'PageUp',
		'PageDown'
	]);

	function intoTheRows(from: EventTarget | null): void {
		if (!(from instanceof HTMLElement)) return;
		const key = filterAt === 'bottom' ? 'ArrowUp' : 'ArrowDown';
		from.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
	}

	function keys(event: KeyboardEvent): void {
		if (event.key === 'Escape' && !inline) {
			event.preventDefault();
			event.stopPropagation();
			flyoutOpen = false;
			return;
		}
		if (NAVIGATION.has(event.key)) return;
		event.stopPropagation();
		if (event.key !== 'Enter') return;
		event.preventDefault();
		if (shown.length === 1 && more === 0) {
			choose(shown[0]);
			return;
		}
		if (shown.length === 0 && canMake) {
			make();
			return;
		}
		intoTheRows(event.currentTarget);
	}
</script>

{#snippet body(choice: PickChoice)}
	{#if choice.depth}
		<span class="step-in" style:--depth={choice.depth} aria-hidden="true"></span>
	{/if}
	{#if choice.picture}
		<span class="face">
			<Avatar
				src={choice.picture.src}
				instead={choice.picture.instead}
				name={choice.name}
				mark={choice.picture.mark ?? false}
				lazy
			/>
		</span>
	{:else}
		<span class="face glyph"><Icon name={icon} {filled} size={16} /></span>
	{/if}
	<span class="name"><MarkedText text={choice.name} {typed} /></span>
	{#if choice.within}
		<span class="within"><span class="unseen">in</span> {choice.within}</span>
	{/if}
	{#if recentIds.has(choice.id)}
		<Tooltip label="Chosen recently">
			<span class="recent" role="img" aria-label="Chosen recently">
				<Icon name="history" size={14} />
			</span>
		</Tooltip>
	{/if}
	{@render hint?.(choice)}
	{#if marking}
		{@const on = onAlready[choice.id] ?? 'none'}
		{#if on === 'some'}
			<Tooltip label={PARTLY_APPLIED}>
				<span class="on-cell"><Checkbox bare state="partly" /></span>
			</Tooltip>
		{:else}
			<span class="on-cell">
				<Checkbox bare state={on === 'all' ? 'on' : 'off'} />
			</span>
		{/if}
	{:else}
		<span class="on-cell">
			<Checkbox bare state={picked.includes(choice.id) ? 'on' : 'off'} />
		</span>
	{/if}
{/snippet}

{#snippet narrowing()}
	<div class="narrowing" class:under={filterAt === 'bottom'}>
		<NarrowBox
			bind:value={typed}
			label="Filter the {plural} list"
			maxlength={kind === 'tag' ? 64 : undefined}
			onkeydown={keys}
			oninput={(event) => askLater(event.currentTarget.value)}
		/>
	</div>
{/snippet}

{#snippet list()}
	<div class="pick">
		{#if filterAt === 'top'}{@render narrowing()}{/if}

		<div class="list" onclickcapture={stayingClick}>
			<Scroller arrows>
				{#if !answered && shown.length === 0}
					<div class="waiting"><Skeleton lines={4} /></div>
				{:else if answered && shown.length === 0 && needle === ''}
					<Empty scope="block">No {plural} yet.</Empty>
				{:else}
					{#each shown as choice (choice.id)}
						{#if marking}
							<ContextMenu.CheckboxItem
								class="item"
								checked={(onAlready[choice.id] ?? 'none') === 'all'}
								indeterminate={(onAlready[choice.id] ?? 'none') === 'some'}
								onSelect={() => choose(choice)}
								oncontextmenu={(event: MouseEvent) => pickAndStay(event, choice)}
								data-choice-id={choice.id}
								textValue={choice.name}
							>
								{@render body(choice)}
							</ContextMenu.CheckboxItem>
						{:else}
							<ContextMenu.Item
								class="item"
								onSelect={() => choose(choice)}
								oncontextmenu={(event: MouseEvent) => pickAndStay(event, choice)}
								data-choice-id={choice.id}
								textValue={choice.name}
							>
								{@render body(choice)}
							</ContextMenu.Item>
						{/if}
					{/each}

					{#if more > 0}
						<p class="rest">{counted(more)} more. Type to filter</p>
					{/if}

					{#if canMake}
						<ContextMenu.Item
							class="item"
							onSelect={make}
							oncontextmenu={(event: MouseEvent) => {
								event.preventDefault();
								event.stopPropagation();
								make();
							}}
						>
							<Icon name="add" size={16} />
							<span class="name">Create {typed.trim()}</span>
						</ContextMenu.Item>
					{:else if shown.length === 0}
						<Empty scope="block">No matches.</Empty>
					{/if}
				{/if}
			</Scroller>
		</div>

		{#if filterAt === 'bottom'}{@render narrowing()}{/if}

		<p class="hint">Right-click or Shift+click to select more than one</p>
		{#if picked.length > 0}
			<ContextMenu.Item class="item" data-finish onSelect={() => {}}>
				<Icon name="check" size={16} />
				<span class="name">Done</span>
			</ContextMenu.Item>
		{/if}
	</div>
{/snippet}

{#if inline}
	{@render list()}
{:else}
	<ContextMenu.Sub bind:open={flyoutOpen} onOpenChange={opened}>
		<ContextMenu.SubTrigger
			class="item"
			bind:ref={flyoutTrigger}
			onpointermove={phoneWidth.yes ? opensOnAPress : undefined}
		>
			{#if icon}<Icon name={icon} {filled} />{/if}
			<span>{label}</span>
			<span class="arrow"><Icon name="chevron_right" size={16} /></span>
		</ContextMenu.SubTrigger>

		<ContextMenu.Portal to={menu.where() ?? undefined}>
			{#if phoneWidth.yes}
				<!-- DRESSED BY: .menu-sheet, .pushed (ContextMenu styles the sheet every menu is at a phone width) -->
				<ContextMenu.SubContentStatic class="ui-menu menu-sheet pushed">
					<SheetHead title={label} live={flyoutOpen} onclose={menu.close} onback={stepBack} />
					{@render list()}
				</ContextMenu.SubContentStatic>
			{:else}
				<ContextMenu.SubContent class="ui-menu">
					{@render list()}
				</ContextMenu.SubContent>
			{/if}
		</ContextMenu.Portal>
	</ContextMenu.Sub>
{/if}

<style>
	.pick {
		display: flex;
		flex-direction: column;
		min-block-size: 0;
	}

	.narrowing {
		padding-block-end: var(--space-1);
	}

	.narrowing.under {
		padding-block: var(--space-1) 0;
	}

	.list {
		flex: 1 1 auto;
		min-block-size: 0;
	}

	.list :global(.scroll-root) {
		max-block-size: calc(var(--space-8) * 8);
	}

	.waiting {
		padding: var(--menu-row-padding);
	}

	.face {
		display: block;
		flex: none;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		border-radius: 50%;
		overflow: hidden;
	}

	.glyph {
		display: grid;
		place-items: center;
		color: var(--sift-ink-3);
	}

	.rest {
		margin: 0;
		padding: var(--menu-row-padding);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.hint {
		margin: 0;
		padding: var(--menu-row-padding);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.hint {
			display: none;
		}
	}

	.on-cell {
		display: grid;
		place-items: center;
		flex: none;
		inline-size: var(--space-4);
		block-size: var(--space-5);
	}

	.name {
		flex: 1 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.step-in {
		flex: none;
		inline-size: calc(var(--depth) * var(--space-5));
	}
	.within {
		flex: 0 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		margin-inline-start: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
	.recent {
		display: inline-flex;
		flex: 0 0 auto;
		margin-inline-start: var(--space-1);
		color: var(--sift-ink-3);
	}
</style>
