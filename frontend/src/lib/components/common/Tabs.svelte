<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';
	import type { IconName } from '$lib/design/icons';

	export const design = {
		name: 'Tabs',
		category: 'control',
		role: 'a row of words, one lit, each an address, a filter or a pane',
		basis: 'bits-ui:Tabs',
		states: [
			'page size, every tab an address',
			'page size, filtering a list in place, one tab waiting on a person',
			'panel size, owning its panes',
			'segmented, a sunk track with the pane showing lifted out of it',
			'segmented as a filter of glyphs, the one answering lifted, its glyph wearing the wave',
			'a tab with nothing in it, which shows no count',
			"a tab that can't be opened",
			'a glyph grayed, its Hint saying why',
			'mid-travel between two panes, the rule passing the tab in between'
		]
	} satisfies DesignEntry;

	export interface TabChoice {
		id: string;
		label: string;
		count?: number;
		attention?: string;
		disabled?: boolean;
		icon?: IconName;
		wave?: boolean;
		hint?: { heading: string; sentence: string };
		shortcut?: string;
		greyed?: { why: string; onpress?: () => void };
		scrolls?: boolean;
	}

	interface Placed {
		x: number;
		y: number;
		width: number;
	}

	const RULES = new Map<string, Placed & { index: number; at: number }>();
	const REMOUNT_MS = 600;

	export interface TabLink extends TabChoice {
		href: string;
	}
</script>

<script lang="ts">
	import { tick, untrack, type Snippet } from 'svelte';
	import { Tabs } from 'bits-ui';
	import { goto } from '$app/navigation';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import Pressable from './Pressable.svelte';
	import Tooltip from './Tooltip.svelte';

	interface Shared {
		size?: 'page' | 'panel';
		label?: string;
	}

	interface Links extends Shared {
		tabs: readonly TabLink[];
		current: string;
		look?: undefined;
		onselect?: undefined;
		controls?: undefined;
		keepFocus?: undefined;
		value?: undefined;
		pane?: undefined;
		fits?: undefined;
		onchange?: undefined;
	}

	interface Values extends Shared {
		tabs: readonly TabChoice[];
		current: string;
		onselect: (id: string) => void;
		controls?: string;
		look?: 'rule' | 'segmented';
		keepFocus?: boolean;
		value?: undefined;
		pane?: undefined;
		fits?: undefined;
		onchange?: undefined;
	}

	interface Panes extends Shared {
		tabs: readonly TabChoice[];
		value: string;
		pane: Snippet<[string]>;
		onchange?: (id: string) => void;
		look?: 'rule' | 'segmented';
		fits?: boolean;
		current?: undefined;
		onselect?: undefined;
		controls?: undefined;
		keepFocus?: undefined;
	}

	type Props = Links | Values | Panes;

	let {
		tabs,
		size = 'page',
		label = 'What to show',
		current,
		onselect,
		controls,
		value = $bindable(),
		pane,
		onchange,
		look = 'rule',
		fits = false,
		keepFocus = false
	}: Props = $props();

	const holdFocus = (event: MouseEvent) => {
		if (keepFocus) event.preventDefault();
	};

	const shows = (count: number | undefined): count is number => count !== undefined && count > 0;

	const hrefOf = (tab: TabChoice) => ('href' in tab ? (tab as TabLink).href : undefined);

	const stop = $derived(tabs.some((tab) => tab.id === current) ? current : tabs[0]?.id);

	function choose(id: string) {
		if (id !== current) onselect?.(id);
	}

	// quirk: SvelteKit follows a link a repaint after the press, so a Back pressed meanwhile loses its entry
	function follow(event: MouseEvent, href: string | undefined) {
		if (href === undefined || event.defaultPrevented || event.button !== 0) return;
		if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		event.preventDefault();
		void goto(href, { replace: true });
	}

	function press(tab: TabChoice) {
		if (tab.greyed) tab.greyed.onpress?.();
		else choose(tab.id);
	}

	function along(event: KeyboardEvent) {
		const row = [
			...(event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('[role="tab"]')
		];
		const at = row.indexOf(document.activeElement as HTMLElement);
		if (at === -1) return;
		const to =
			event.key === 'ArrowRight'
				? (at + 1) % row.length
				: event.key === 'ArrowLeft'
					? (at - 1 + row.length) % row.length
					: event.key === 'Home'
						? 0
						: event.key === 'End'
							? row.length - 1
							: -1;
		if (to === -1) return;
		event.preventDefault();
		row[to].focus();
	}

	const found = $derived(tabs.findIndex((tab) => tab.id === (pane ? value : current)));

	const at = $derived(found < 0 ? 0 : found);

	const chosen = $derived(found >= 0 && tabs.length > 0);

	let cameFrom = 0;
	let crossed = $state(1);

	$effect.pre(() => {
		const going = at;
		if (going === cameFrom) return;
		crossed = Math.abs(going - cameFrom);
		cameFrom = going;
	});

	function laidOut(props: Record<string, unknown>): Record<string, unknown> {
		const rest = { ...props };
		delete rest.hidden;
		return rest;
	}

	let panes = $state<(HTMLElement | null)[]>([]);
	let tallest = $state<number | null>(null);

	$effect(() => {
		const boxes = panes.filter((one): one is HTMLElement => one !== null);
		if (boxes.length === 0) return;
		const measured = boxes.filter((_, index) => !tabs[index]?.scrolls);
		const showing = fits ? panes[at] : null;
		const counting = showing ? [showing] : measured.length > 0 ? measured : boxes;
		const laidOutHeight = new Map<Element, number>();
		const measure = () => {
			let most = 0;
			for (const box of counting) {
				most = Math.max(most, laidOutHeight.get(box) ?? box.getBoundingClientRect().height);
			}
			tallest = most;
		};
		measure();
		const watch = new ResizeObserver((entries) => {
			for (const entry of entries) {
				const size = entry.borderBoxSize?.[0]?.blockSize;
				if (size !== undefined) laidOutHeight.set(entry.target, size);
			}
			measure();
		});
		for (const box of boxes) watch.observe(box);
		return () => watch.disconnect();
	});

	let row = $state<HTMLElement | null>(null);
	let under = $state<Placed | null>(null);
	let travel = $state(0);
	let lastIndex = -1;

	function placeIn(box: HTMLElement): Placed | null {
		const lit = box.querySelector<HTMLElement>('.tab.here');
		if (lit === null) return null;
		let x = lit.offsetLeft;
		let y = lit.offsetTop;
		let from = lit.offsetParent as HTMLElement | null;
		while (from !== null && from !== box && box.contains(from)) {
			x += from.offsetLeft;
			y += from.offsetTop;
			from = from.offsetParent as HTMLElement | null;
		}
		return { x, y: y + lit.offsetHeight, width: lit.offsetWidth };
	}

	const rowKey = $derived(tabs.map((tab) => tab.id).join('|'));

	$effect(() => {
		const box = row;
		const index = tabs.findIndex((tab) => tab.id === current);
		const key = rowKey;
		if (box === null || pane) return;
		const here = placeIn(box);
		const left = lastIndex < 0 ? RULES.get(key) : undefined;
		const from =
			lastIndex >= 0 ? lastIndex : left && Date.now() - left.at < REMOUNT_MS ? left.index : index;
		lastIndex = index;
		if (here !== null) RULES.set(key, { ...here, index, at: 0 });
		let aimed = here;
		if (from === index || from < 0 || index < 0 || here === null) {
			travel = 0;
			under = here;
		} else if (untrack(() => under) === null && left) {
			travel = 0;
			under = left;
			void tick().then(() => {
				void box.offsetWidth;
				travel = Math.abs(index - from);
				aimed = placeIn(box);
				under = aimed;
			});
		} else {
			travel = Math.abs(index - from);
			under = here;
		}
		const watch = new ResizeObserver(() => {
			const now = placeIn(box);
			if (
				now === null ||
				(aimed && now.x === aimed.x && now.y === aimed.y && now.width === aimed.width)
			)
				return;
			aimed = now;
			RULES.set(key, { ...now, index, at: 0 });
			travel = 0;
			under = now;
		});
		watch.observe(box);
		for (const tab of box.querySelectorAll('.tab')) watch.observe(tab);
		return () => {
			watch.disconnect();
			const was = RULES.get(key);
			if (was) was.at = Date.now();
		};
	});
</script>

{#snippet words(tab: TabChoice)}
	{tab.label}{#if shows(tab.count)}<span class="count">
			{counted(tab.count)}
		</span>{/if}{#if tab.attention}<span class="attention">
			<Tooltip label={tab.attention}>
				<Icon name="data_info_alert" size={16} label={tab.attention} />
			</Tooltip>
		</span>{/if}
{/snippet}

{#snippet rule()}
	{#if under !== null}
		<span
			class="under"
			aria-hidden="true"
			style:--x="{under.x}px"
			style:--y="{under.y}px"
			style:--w="{under.width}px"
			style:--crossed={travel}
		></span>
	{/if}
{/snippet}

{#if pane}
	<Tabs.Root bind:value onValueChange={(next: string) => onchange?.(next)} activationMode="manual">
		{#snippet child({ props: root })}
			<div
				{...root}
				class="panes"
				class:page={size === 'page'}
				class:panel={size === 'panel'}
				class:segmented={look === 'segmented'}
				style:--at={at}
				style:--panes={crossed}
			>
				<Tabs.List aria-label={label}>
					{#snippet child({ props: list })}
						<div {...list} class="track" style:--tabs={tabs.length}>
							{#if chosen && look === 'segmented'}
								<span class="pill" aria-hidden="true"></span>
							{:else if chosen}
								<span class="rule" aria-hidden="true"></span>
							{/if}
							{#each tabs as tab (tab.id)}
								<Tabs.Trigger value={tab.id} disabled={tab.disabled}>
									{#snippet child({ props: trigger })}
										<button {...trigger} class="tab">{@render words(tab)}</button>
									{/snippet}
								</Tabs.Trigger>
							{/each}
						</div>
					{/snippet}
				</Tabs.List>

				<div class="window" style:--tallest={tallest === null ? null : `${tallest}px`}>
					<div class="rail">
						{#each tabs as tab, index (tab.id)}
							<Tabs.Content value={tab.id}>
								{#snippet child({ props: content })}
									<div
										{...laidOut(content)}
										class="pane"
										class:bounded={tab.scrolls && !fits}
										inert={index === at ? undefined : true}
										aria-hidden={index === at ? undefined : 'true'}
										bind:this={panes[index]}
									>
										{@render pane(tab.id)}
									</div>
								{/snippet}
							</Tabs.Content>
						{/each}
					</div>
				</div>
			</div>
		{/snippet}
	</Tabs.Root>
{:else if onselect && look === 'segmented'}
	<div
		class="segmented"
		class:page={size === 'page'}
		class:panel={size === 'panel'}
		class:glyphs={tabs.some((tab) => tab.icon)}
		style:--at={at}
		style:--panes={crossed}
	>
		<div
			class="track"
			role="tablist"
			aria-label={label}
			tabindex="-1"
			onkeydown={along}
			style:--tabs={tabs.length}
		>
			{#if chosen}
				<span class="pill" aria-hidden="true"></span>
			{/if}
			{#each tabs as tab (tab.id)}
				{#if tab.icon}
					<Tooltip
						label={tab.greyed?.why ?? tab.hint?.sentence ?? tab.label}
						heading={tab.greyed ? tab.label : tab.hint?.heading}
						shortcut={tab.greyed ? undefined : tab.shortcut}
						placement="bottom"
					>
						<Pressable
							feedback="none"
							radius="sm"
							role="tab"
							aria-label={tab.label}
							aria-selected={tab.id === current}
							aria-disabled={tab.greyed && !tab.greyed.onpress ? 'true' : undefined}
							aria-controls={controls}
							tabindex={tab.id === stop ? 0 : -1}
							onmousedown={holdFocus}
							onclick={() => press(tab)}
						>
							<span
								class="tab"
								class:here={tab.id === current}
								class:wave={tab.wave}
								class:greyed={tab.greyed}
								class:inert={tab.greyed && !tab.greyed.onpress}
							>
								<Icon name={tab.icon} size={18} />
							</span>
						</Pressable>
					</Tooltip>
				{:else}
					<Pressable
						feedback="none"
						radius="sm"
						role="tab"
						aria-selected={tab.id === current}
						aria-controls={controls}
						tabindex={tab.id === stop ? 0 : -1}
						onmousedown={holdFocus}
						onclick={() => choose(tab.id)}
					>
						<span class="tab" class:here={tab.id === current}>{@render words(tab)}</span>
					</Pressable>
				{/if}
			{/each}
		</div>
	</div>
{:else if onselect}
	<div
		class="row"
		class:page={size === 'page'}
		class:panel={size === 'panel'}
		class:travels={under !== null}
		bind:this={row}
		role="tablist"
		aria-label={label}
		tabindex="-1"
		onkeydown={along}
	>
		{@render rule()}
		{#each tabs as tab (tab.id)}
			<Pressable
				feedback="none"
				radius="sm"
				role="tab"
				aria-selected={tab.id === current}
				aria-controls={controls}
				tabindex={tab.id === stop ? 0 : -1}
				onclick={() => choose(tab.id)}
			>
				<span class="tab" class:here={tab.id === current}>{@render words(tab)}</span>
			</Pressable>
		{/each}
	</div>
{:else}
	<nav
		class="row"
		class:page={size === 'page'}
		class:panel={size === 'panel'}
		class:travels={under !== null}
		bind:this={row}
		aria-label={label}
	>
		{@render rule()}
		{#each tabs as tab (tab.id)}
			<a
				class="tab"
				class:here={tab.id === current}
				href={hrefOf(tab)}
				aria-current={tab.id === current ? 'page' : undefined}
				onclick={(event) => follow(event, hrefOf(tab))}
			>
				{@render words(tab)}
			</a>
		{/each}
	</nav>
{/if}

<style>
	.row {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-4);
		min-inline-size: 0;
		position: relative;
	}

	.row.panel {
		gap: var(--space-3);
	}

	.under,
	.rule,
	.pill,
	.rail {
		--pace: calc(
			min(var(--crossed-tabs), 1) *
				min(var(--dur-fast) + (var(--crossed-tabs) - 1) * var(--dur-instant) / 2, var(--dur-slow))
		);
	}

	.under {
		--crossed-tabs: var(--crossed);
	}

	.rule,
	.pill,
	.rail {
		--crossed-tabs: var(--panes, 1);
	}

	.under {
		position: absolute;
		inset-block-start: 0;
		inset-inline-start: 0;
		inline-size: var(--w);
		border-block-end: 2px solid var(--sift-accent);
		translate: var(--x) calc(var(--y) - 2px);
		transition:
			translate var(--pace) var(--ease),
			inline-size var(--pace) var(--ease);
		pointer-events: none;
	}

	.travels .here {
		border-block-end-color: transparent;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:where(.tab) {
			position: relative;
			min-inline-size: calc(var(--touch-target) - var(--space-4));
			text-align: center;
			user-select: none;
		}

		.tab::after {
			--tab-short: min(0px, calc((100% + var(--tab-rule) - var(--touch-target)) / 2));
			content: '';
			position: absolute;
			inset-block-start: var(--tab-short);
			inset-block-end: calc(var(--tab-short) - var(--tab-rule));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	.tab {
		display: inline-block;
		color: var(--sift-ink-3);
		text-decoration: none;
		white-space: nowrap;
		padding-block-end: var(--space-1);
		--tab-rule: 2px;
		border-block-end: var(--tab-rule) solid transparent;
		transition:
			color var(--dur-instant) var(--ease),
			border-color var(--dur-instant) var(--ease);
	}

	.page .tab {
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
	}

	.panel .tab {
		font: var(--text-label);
	}

	@media (hover: hover) {
		.tab:not(.here):hover:not(:disabled) {
			color: var(--sift-ink-2);
			border-block-end-color: var(--sift-line-strong);
		}
	}

	.tab:focus-visible {
		outline: none;
		border-radius: var(--radius-sm);
		box-shadow: var(--focus-ring);
	}

	.here {
		color: var(--sift-ink);
		border-block-end-color: var(--sift-accent);
	}

	.attention {
		margin-inline-start: var(--space-2);
		color: var(--sift-warn);
		vertical-align: middle;
	}

	.count {
		margin-inline-start: var(--space-2);
		font: var(--text-label);
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}

	.panel .count {
		margin-inline-start: var(--space-1);
		font: var(--text-micro);
	}

	.panes {
		display: grid;
		grid-template-rows: auto minmax(0, 1fr);
		gap: var(--space-2);
		min-block-size: 0;
	}

	.track {
		position: relative;
		display: grid;
		grid-auto-flow: column;
		grid-auto-columns: 1fr;
		gap: var(--space-3);
	}

	.track .tab {
		min-inline-size: 0;
		padding: var(--space-1) 0;
		border-inline: 0;
		border-block-start: 0;
		background: transparent;
		text-align: center;
		cursor: pointer;
	}

	.track .tab[data-state='active'] {
		color: var(--sift-ink);
	}

	.track .tab[data-state='active']:hover {
		border-block-end-color: transparent;
	}

	.tab:disabled {
		cursor: not-allowed;
		opacity: 0.5;
	}

	.tab[data-state='active'] .count {
		color: var(--sift-ink-2);
	}

	.rule {
		position: absolute;
		inset-block-end: 0;
		inset-inline-start: 0;
		border-block-end: 2px solid var(--sift-accent);
		inline-size: calc((100% - (var(--tabs) - 1) * var(--space-3)) / var(--tabs));
		translate: calc(var(--at) * (100% + var(--space-3))) 0;
		transition:
			translate var(--pace) var(--ease),
			inline-size var(--dur-fast) var(--ease);
	}

	.segmented .track {
		gap: var(--space-1);
		padding: var(--space-1);
		border-radius: var(--radius-md);
		background: var(--sift-surface-1);
		border: 1px solid var(--sift-line);
	}

	.segmented .track .tab {
		display: block;
		position: relative;
		padding: var(--space-1) var(--space-2);
		border-block-end: 0;
		border-radius: var(--radius-sm);
		transition:
			background-color var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	.segmented .track .tab:hover:not([data-state='active']):not(.here, .inert):not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.segmented .track .tab:active:not([data-state='active']):not(.here, .inert):not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), transparent);
	}

	.pill {
		position: absolute;
		inset-block: var(--space-1);
		inset-inline-start: var(--space-1);
		inline-size: calc(
			(100% - 2 * var(--space-1) - (var(--tabs) - 1) * var(--space-1)) / var(--tabs)
		);
		border-radius: var(--radius-sm);
		background: var(--sift-surface-4);
		translate: calc(var(--at) * (100% + var(--space-1))) 0;
		transition:
			translate var(--pace) var(--ease),
			inline-size var(--dur-fast) var(--ease);
	}

	.segmented.glyphs .track {
		display: inline-grid;
		block-size: calc(var(--control-height) - var(--space-1));
		vertical-align: middle;
	}

	.segmented.glyphs .track .tab {
		display: grid;
		place-items: center;
		inline-size: calc(var(--control-height) - 3 * var(--space-1));
		block-size: 100%;
		padding: 0;
	}

	.segmented .tab.greyed > :global(.icon) {
		opacity: var(--disabled-opacity);
	}

	.segmented .track .tab.inert {
		cursor: default;
	}

	.segmented .tab.here.wave > :global(.icon) {
		background-image: var(--sift-wave);
		background-size: 300% 100%;
		background-clip: text;
		-webkit-background-clip: text;
		color: transparent;
		--pan-to: 300%;
		animation: pan var(--dur-drift) linear infinite;
	}

	.window {
		overflow: hidden;
		min-block-size: 0;
		block-size: var(--tallest, auto);
		max-block-size: 100%;
		transition: block-size var(--dur-fast) var(--ease);
	}

	.rail {
		display: flex;
		align-items: flex-start;
		inline-size: 100%;
		translate: calc(var(--at) * -100%) 0;
		transition: translate var(--pace) var(--ease);
	}

	.pane {
		flex: none;
		inline-size: 100%;
		min-inline-size: 0;
		min-block-size: 0;
	}

	.pane.bounded {
		block-size: var(--tallest, auto);
	}

	:global(:root[data-motion='reduce']) .rail,
	:global(:root[data-motion='reduce']) .window,
	:global(:root[data-motion='reduce']) .rule,
	:global(:root[data-motion='reduce']) .pill,
	:global(:root[data-motion='reduce']) .under {
		transition: none;
	}

	:global(:root[data-motion='reduce']) .segmented .tab.here.wave > :global(.icon) {
		animation: none;
		background-position: 40% 50%;
	}

	.pane:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
</style>
