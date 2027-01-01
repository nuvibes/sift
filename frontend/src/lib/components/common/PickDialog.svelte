<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PickDialog',
		category: 'surface',
		role: 'a dialog that offers a list to pick from and one finishing act',
		basis: 'composes:Modal,NarrowBox',
		states: ['open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	/* WHY NOT BITS-UI: the dialog behaviour IS bits-ui's: one layer down, in Modal, which this composes. */
	import { untrack, type Snippet } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Modal from './Modal.svelte';
	import NarrowBox from './NarrowBox.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import Scroller from './Scroller.svelte';
	import Avatar from './Avatar.svelte';
	import Checkbox from './Checkbox.svelte';
	import Tooltip from './Tooltip.svelte';
	import {
		PICK_PAGE,
		noteUse,
		recallPicks,
		remembered,
		type FrequentKind,
		type Named
	} from '$lib/search/frequent.svelte';
	import { byName } from '$lib/search/name-order';
	import { PARTLY_APPLIED } from './pick-labels';
	import type { OnAlready, PickChoice } from './verbs';

	export interface Choice {
		id: string;
		name: string;
	}

	interface Props {
		open?: boolean;
		title: string;
		subject: string;
		choices: readonly PickChoice[];
		createLabel?: string;
		placeholder?: string;
		maxlength?: number;
		none?: string;
		confirmLabel: (on: number, off: number, ticked: readonly Choice[]) => string;
		onpick: (choices: Choice[]) => void;
		kind?: FrequentKind;
		already?: () => Promise<Record<string, OnAlready>>;
		onunpick?: (choices: Choice[]) => void;
		onsearch?: (typed: string) => Promise<PickChoice[]>;
		single?: boolean;
		preset?: string;
		oncreate?: (name: string) => Promise<Choice | null> | void;
		head?: Snippet;
		restart?: unknown;
	}

	let {
		open = $bindable(false),
		title,
		subject,
		choices,
		createLabel,
		placeholder = 'Search',
		maxlength,
		none,
		confirmLabel,
		onpick,
		oncreate,
		onsearch,
		kind,
		already,
		onunpick,
		single = false,
		preset,
		head,
		restart
	}: Props = $props();

	let typed = $state('');
	let marks = $state<Record<string, OnAlready>>({});
	const wanted = new SvelteMap<string, OnAlready>();

	const marking = $derived(already !== undefined && onunpick !== undefined);

	function stateOf(id: string): OnAlready {
		return wanted.get(id) ?? marks[id] ?? 'none';
	}

	let order = $state<readonly Named[]>([]);
	let made = $state<PickChoice[]>([]);
	let making = $state(false);

	let opening = 0;

	function begin(): void {
		const mine = ++opening;
		typed = '';
		wanted.clear();
		made = [];
		marks = {};
		if (marking && already) {
			void already()
				.then((answer) => {
					if (mine === opening) marks = answer;
				})
				.catch(() => {
					if (mine === opening) marks = {};
				});
		}
		if (preset) wanted.set(preset, 'all');
		if (kind) {
			order = remembered(kind);
			void recallPicks().then(() => {
				if (mine === opening) order = remembered(kind);
			});
		}
	}

	$effect(() => {
		if (!open) return;
		void restart;
		untrack(begin);
	});

	let found = $state<PickChoice[]>([]);
	$effect(() => {
		const asked = typed.trim();
		if (!onsearch || !asked) {
			found = [];
			return;
		}
		const timer = setTimeout(() => {
			void onsearch(asked).then((answer) => {
				if (typed.trim() === asked) found = answer;
			});
		}, 150);
		return () => clearTimeout(timer);
	});

	const everything = $derived([
		...made.filter((one) => !choices.some((choice) => choice.id === one.id)),
		...choices,
		...found.filter(
			(one) => !choices.some((choice) => choice.id === one.id) && !made.some((m) => m.id === one.id)
		)
	]);

	const matching = $derived.by(() => {
		const needle = typed.trim().toLowerCase();
		const pool =
			needle === ''
				? everything
				: everything.filter((choice) => choice.name.toLowerCase().includes(needle));
		const rank = new Map(order.map((one, at) => [one.id, at] as const));
		const recent = pool
			.filter((choice) => rank.has(choice.id))
			.sort((one, other) => rank.get(one.id)! - rank.get(other.id)!);
		const rest = pool.filter((choice) => !rank.has(choice.id));
		return [...recent, ...(kind ? [...rest].sort(byName) : rest)];
	});

	const recentIds = $derived(new Set(order.map((one) => one.id)));

	const faces = $derived(kind !== undefined || everything.some((one) => one.picture !== undefined));

	const isNew = $derived(
		typed.trim() !== '' &&
			!everything.some((choice) => choice.name.toLowerCase() === typed.trim().toLowerCase())
	);

	function toggle(choice: PickChoice) {
		if (choice.refused) return;
		if (kind) noteUse(kind, choice);
		const next = stateOf(choice.id) === 'all' ? 'none' : 'all';
		if (single && next === 'all')
			for (const other of everything)
				if (other.id !== choice.id && stateOf(other.id) === 'all') wanted.set(other.id, 'none');
		wanted.set(choice.id, next);
	}

	const changing = $derived.by(() => {
		let on = 0;
		let off = 0;
		const ticked: Choice[] = [];
		for (const choice of everything) {
			const was = marks[choice.id] ?? 'none';
			const now = stateOf(choice.id);
			if (now === 'all') ticked.push(choice);
			if (now === 'all' && was !== 'all') on += 1;
			else if (now === 'none' && was !== 'none') off += 1;
		}
		return { on, off, ticked };
	});

	function finish(justMade?: Choice) {
		const pool = justMade ? [justMade, ...everything] : everything;
		const on = new Map<string, Choice>();
		const off = new Map<string, Choice>();
		for (const choice of pool) {
			const was = marks[choice.id] ?? 'none';
			const now = stateOf(choice.id);
			if (now === 'all' && was !== 'all' && !on.has(choice.id)) on.set(choice.id, choice);
			if (now === 'none' && was !== 'none' && !off.has(choice.id)) off.set(choice.id, choice);
		}
		const chosen = [...on.values()];
		const dropped = [...off.values()];
		if (chosen.length === 0 && dropped.length === 0) return;
		if (chosen.length > 0) onpick(chosen);
		if (dropped.length > 0) onunpick?.(dropped);
		open = false;
	}

	async function create() {
		const name = typed.trim();
		if (!name || !oncreate || making) return;
		making = true;
		try {
			const fresh = await oncreate(name);
			if (fresh) {
				made = [fresh, ...made];
				if (kind) noteUse(kind, fresh);
				wanted.set(fresh.id, 'all');
				typed = '';
				finish(fresh);
			}
		} catch (failure) {
			toasts.show(
				failure instanceof ApiError && failure.detail
					? failure.detail
					: `${name} couldn't be created`,
				{ tone: 'error', failure }
			);
		} finally {
			making = false;
		}
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key !== 'Enter') return;
		event.preventDefault();
		const first = matching[0];
		if (first && !isNew) {
			toggle(first);
			typed = '';
			return;
		}
		if (isNew && createLabel) void create();
	}
</script>

<Modal bind:open {title} description={subject} sheetClass="pick-sheet" scrolls={false}>
	{#if head}
		<div class="head">{@render head()}</div>
	{/if}
	<!-- svelte-ignore a11y_autofocus: the sheet exists to be typed into -->
	<NarrowBox
		class="pick-box"
		size="medium"
		bind:value={typed}
		{placeholder}
		label={placeholder}
		maxlength={maxlength ?? (kind === 'tag' ? 64 : 120)}
		autofocus={!phoneWidth.yes}
		onkeydown={onKeydown}
	/>

	{#if matching.length === 0 && !isNew}
		<p class="none">{none ?? 'No matches.'}</p>
	{:else}
		<div class="rows-box">
			<Scroller>
				<ul class="rows">
					{#each matching.slice(0, PICK_PAGE) as choice (choice.id)}
						<li>
							<button
								type="button"
								class:ticked={stateOf(choice.id) === 'all'}
								class:refused={Boolean(choice.refused)}
								aria-disabled={choice.refused ? 'true' : undefined}
								aria-describedby={choice.refused ? `pick-refused-${choice.id}` : undefined}
								aria-pressed={stateOf(choice.id) === 'all'
									? 'true'
									: marking && stateOf(choice.id) === 'some'
										? 'mixed'
										: 'false'}
								onclick={() => toggle(choice)}
							>
								<span class="tick">
									{#if choice.refused}
										<Icon name="do_not_disturb_on" filled size={18} />
									{:else if marking && stateOf(choice.id) === 'some'}
										<Tooltip label={PARTLY_APPLIED}>
											<Checkbox state="partly" mark label={choice.name} />
										</Tooltip>
									{:else}
										<Checkbox
											state={stateOf(choice.id) === 'all' ? 'on' : 'off'}
											mark
											label={choice.name}
										/>
									{/if}
								</span>

								{#if faces}
									<span class="face">
										<Avatar
											src={choice.picture?.src}
											instead={choice.picture?.instead}
											name={choice.name}
											mark={choice.picture?.mark ?? false}
											lazy
										/>
									</span>
								{/if}
								{#if choice.strength && !choice.refused}
									<span class="named">
										<span class="name">{choice.name}</span>
										<span class="thin" data-band={choice.strength.band}>
											<span class="band" aria-hidden="true"></span>
											{choice.strength.said}
										</span>
									</span>
								{:else}
									<span class="name">{choice.name}</span>
								{/if}
								{#if choice.refused}
									<span class="why-not" id="pick-refused-{choice.id}">{choice.refused}</span>
								{:else if choice.within}
									<span class="within"><span class="unseen">in </span>{choice.within}</span>
								{/if}
								{#if recentIds.has(choice.id)}
									<Tooltip label="Chosen recently">
										<span class="recent" role="img" aria-label="Chosen recently">
											<Icon name="history" size={14} />
										</span>
									</Tooltip>
								{/if}
							</button>
						</li>
					{/each}
				</ul>
				{#if matching.length > PICK_PAGE}
					<p class="rest">
						{counted(matching.length - PICK_PAGE)} more. Type to filter
					</p>
				{/if}
			</Scroller>
		</div>
	{/if}

	{#if createLabel && isNew}
		<button type="button" class="make" disabled={making} onclick={() => void create()}>
			{createLabel} "{typed.trim()}"
		</button>
	{/if}

	<div class="buttons">
		<button type="button" class="cancel" onclick={() => (open = false)}>Cancel</button>
		<button
			type="button"
			class="confirm"
			disabled={changing.on + changing.off === 0}
			onclick={() => finish()}
		>
			{confirmLabel(changing.on, changing.off, changing.ticked)}
		</button>
	</div>
</Modal>

<style>
	.rest {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	:global(.pick-sheet) {
		--sheet-inline: 420px;
	}

	.head {
		margin-block-start: var(--space-3);
	}

	:global(.pick-sheet .pick-box) {
		margin-block: var(--space-3) var(--space-2);
	}

	.rows-box {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		max-block-size: 40vh;
		margin: 0 0 var(--space-3);
	}

	.rows {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.rows button {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		inline-size: 100%;
		padding: var(--space-2) var(--space-3);
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink);
		font: var(--text-body);
		text-align: start;
		cursor: pointer;
	}

	.rows button {
		transition: background var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.rows button {
			min-block-size: var(--touch-target);
		}

		.rows-box {
			flex: 0 1 auto;
			min-block-size: 0;
			max-block-size: none;
		}
	}

	.name {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.within {
		flex: 0 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.named {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.thin {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.band {
		--band-orange: color-mix(in oklch, var(--sift-bad-text), var(--sift-warn));
		flex: none;
		inline-size: var(--space-3);
		block-size: var(--space-1);
		border-radius: var(--radius-full);
		background: linear-gradient(90deg, var(--sift-bad-text), var(--band-orange));
	}

	.thin[data-band='fair'] .band {
		background: linear-gradient(90deg, var(--band-orange), var(--sift-warn));
	}

	.thin[data-band='good'] .band {
		background: linear-gradient(90deg, var(--sift-warn), var(--sift-ok));
	}

	@media (hover: hover) {
		.rows button:hover {
			background: var(--sift-surface-4);
		}
	}

	.rows button.refused {
		cursor: default;
	}

	.rows button.refused:hover {
		background: transparent;
	}

	.refused .tick {
		color: var(--sift-bad-text);
	}

	.why-not {
		flex: 0 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-bad-text);
		font: var(--text-body-sm);
	}

	.rows button:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.tick {
		display: inline-flex;
		flex: none;
	}

	.face {
		display: block;
		flex: none;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		border-radius: 50%;
		overflow: hidden;
	}

	.rows button.ticked {
		background: var(--sift-accent-bg);
	}

	.make {
		align-self: flex-start;
		margin-block-end: var(--space-3);
		padding: var(--space-2) var(--space-3);
		border: 1px dashed var(--sift-line-strong);
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		cursor: pointer;
	}

	.make {
		transition:
			color var(--dur-instant) var(--ease),
			border-color var(--dur-instant) var(--ease);
	}

	.make:hover:not(:disabled) {
		color: var(--sift-ink);
		border-color: var(--sift-ink-3);
	}

	.make:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.none {
		margin: 0 0 var(--space-3);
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
