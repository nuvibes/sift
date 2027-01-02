<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';
	import { FIRST_FEW } from './first-few';
	import { nextStep } from './show-more.svelte';

	export const design = {
		name: 'Select',
		category: 'control',
		role: 'one value picked from a list, searchable when the list is long',
		basis: 'bits-ui:Select',
		states: ['closed', 'open', 'searchable', 'disabled']
	} satisfies DesignEntry;

	export const CHOOSER_CHEVRON = 18;
</script>

<script lang="ts">
	import NarrowBox from './NarrowBox.svelte';
	import Scroller from './Scroller.svelte';
	import PageShield from './PageShield.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import { sheetPresses } from './menu-touch';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { Select } from 'bits-ui';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import Tooltip from './Tooltip.svelte';
	import { fromBar } from '$lib/shell/motion.svelte';
	import { matches } from '$lib/shell/shortcuts';
	import { untrack, type Snippet } from 'svelte';
	import type { IconName } from '$lib/design/icons';

	export interface SelectOption {
		value: string;
		label: string;
		detail?: string;
		note?: string;
		disabled?: boolean;
		unavailable?: boolean;
		action?: boolean;
		tooltip?: string;
	}

	interface Props {
		value?: string;
		options: SelectOption[];
		id?: string;
		onValueChange?: (value: string) => void;
		onAction?: (value: string) => void;
		disabled?: boolean;
		label?: string;
		describedBy?: string;
		invalid?: boolean;
		placeholder?: string;
		class?: string;
		icon?: IconName;
		portalTo?: Element | null;
		onOpenChange?: (open: boolean) => void;
		open?: boolean;
		spare?: HTMLElement | null;
		onListPointer?: (inside: boolean) => void;
		preview?: Snippet<[SelectOption]>;
		optionLabel?: Snippet<[SelectOption]>;
		searchable?: boolean;
		sizeTo?: readonly string[];
		fromTheBar?: boolean;
		pins?: { pinned: (value: string) => boolean; toggle: (value: string) => void };
	}

	let {
		value = $bindable(),
		options,
		id,
		onValueChange,
		onAction,
		disabled = false,
		label,
		describedBy,
		invalid = false,
		placeholder,
		class: klass,
		portalTo,
		onOpenChange,
		icon,
		open = $bindable(false),
		spare = null,
		onListPointer,
		preview,
		optionLabel,
		pins,
		searchable,
		sizeTo = [],
		fromTheBar = false
	}: Props = $props();

	const NARROW_PAST = 10;

	let trigger = $state<HTMLElement | null>(null);

	const panel = $derived.by(() => {
		void open;
		return trigger?.closest('[aria-modal="true"]') ?? undefined;
	});
	const CLEAR_OF_EDGE = 8;

	const heading = $derived(
		label ?? (trigger as HTMLButtonElement | null)?.labels?.[0]?.textContent?.trim() ?? ''
	);

	const uid = $props.id();
	const nameId = `${uid}-name`;
	const valueId = `${uid}-value`;
	let namedBy = $state<string | undefined>(undefined);
	$effect(() => {
		if (label !== undefined) {
			namedBy = `${nameId} ${valueId}`;
			return;
		}
		const labels = [...((trigger as HTMLButtonElement | null)?.labels ?? [])];
		namedBy =
			labels.length === 0
				? undefined
				: [...labels.map((one, at) => (one.id ||= `${uid}-label-${at}`)), valueId].join(' ');
	});

	const sheet = sheetPresses();
	$effect(() => {
		if (!open) sheet.reset();
	});

	const chosen = $derived(options.find((one) => one.value === value));

	let pointerDriven = $state(false);

	let keyed = $state(false);
	$effect(() => {
		if (!open) return;
		keyed = !untrack(() => pointerDriven);
		const key = () => (keyed = true);
		const point = () => (keyed = false);
		window.addEventListener('keydown', key, true);
		window.addEventListener('pointermove', point, true);
		return () => {
			window.removeEventListener('keydown', key, true);
			window.removeEventListener('pointermove', point, true);
		};
	});

	function changed(next: boolean): void {
		// quirk: Chromium matches :focus-visible on an element focused by script after a pointer press
		if (!next && pointerDriven) {
			pointerDriven = false;
			if (!keyed) trigger?.blur();
		}
		if (!next) {
			typed = '';
			unfolded = FIRST_FEW;
		}
		onOpenChange?.(next);
	}

	function shut(): void {
		open = false;
		changed(false);
	}

	closesOnBack({ open: () => open, close: shut });

	const NOTHING = 'no answer was chosen';
	const answerable = $derived(options.some((o) => o.value === ''));
	const inward = $derived(options.map((o) => (o.value === '' ? { ...o, value: NOTHING } : o)));
	let typed = $state('');
	let unfolded = $state(FIRST_FEW);
	const MORE = 'show more of this list';
	const folded = $derived.by(() => {
		let seen = 0;
		const rows = inward.filter((one) => !one.unavailable || ++seen <= unfolded);
		return { rows, more: nextStep({ shown: unfolded, total: seen }) };
	});
	const listed = $derived(
		typed.trim() === ''
			? folded.rows
			: inward.filter((one) =>
					one.label.toLocaleLowerCase().includes(typed.trim().toLocaleLowerCase())
				)
	);
	const reveals = $derived(typed.trim() === '' ? folded.more : 0);
	const shown = $derived(value === '' && answerable ? NOTHING : value);
	const narrowing = $derived(searchable !== false && options.length > NARROW_PAST);

	const sizing = $derived(options.length <= NARROW_PAST);
	const sized = $derived(options.filter((one) => !one.action));

	const acting = $derived(
		new Set(
			options.filter((one) => one.action).map((one) => (one.value === '' ? NOTHING : one.value))
		)
	);

	const closed = $derived(
		new Set(options.filter((one) => one.unavailable).map((one) => one.value))
	);

	function highlightedIn(list: ParentNode | null | undefined): string | null {
		return (
			list?.querySelector('[data-highlighted][data-value]')?.getAttribute('data-value') ?? null
		);
	}

	function heldOpen(event: KeyboardEvent, value: string | null): boolean {
		if (value === null || (!closed.has(value) && value !== MORE)) return false;
		if (event.key !== 'Enter' && event.key !== ' ') return false;
		event.preventDefault();
		event.stopImmediatePropagation();
		if (value === MORE) unfolded += reveals;
		return true;
	}

	function triggerKey(event: KeyboardEvent): void {
		if (!open) return;
		pinKeyIn(event, document.getElementById(trigger?.getAttribute('aria-controls') ?? ''));
	}

	function pinKey(event: KeyboardEvent): void {
		pinKeyIn(event, event.currentTarget as HTMLElement);
	}

	function pinKeyIn(event: KeyboardEvent, list: ParentNode | null): void {
		const value = highlightedIn(list);
		if (value == null || heldOpen(event, value)) return;
		if (!pins || closed.has(value) || value === MORE || !matches(event, 'select.pin')) return;
		event.preventDefault();
		event.stopPropagation();
		pins.toggle(value);
	}

	function chose(next: string): void {
		if (closed.has(next) || next === MORE) return;
		if (acting.has(next)) {
			onAction?.(next === NOTHING ? '' : next);
			return;
		}
		const answer = next === NOTHING ? '' : next;
		value = answer;
		onValueChange?.(answer);
	}
</script>

<Select.Root
	type="single"
	bind:open
	bind:value={() => shown ?? '', chose}
	items={inward}
	{disabled}
	onOpenChange={changed}
>
	{#if label !== undefined}<span id={nameId} hidden>{label}</span>{/if}
	<Select.Trigger
		{id}
		bind:ref={trigger}
		onpointerdown={() => (pointerDriven = true)}
		onkeydowncapture={triggerKey}
		class={`ui-select ${klass ?? ''}`}
		aria-label={label}
		aria-labelledby={namedBy}
		aria-describedby={describedBy}
		aria-invalid={invalid || undefined}
		data-invalid={invalid ? '' : undefined}
	>
		{#if icon}
			<Icon name={icon} size={18} />
			<span class="unseen" id={valueId}><Select.Value {placeholder} /></span>
		{:else}
			{#if preview && chosen}
				<span class="ui-select-item-preview">{@render preview(chosen)}</span>
			{/if}
			<span class="ui-select-answers">
				<span class="ui-select-value" id={valueId}>
					{#if optionLabel && chosen}
						{@render optionLabel(chosen)}
					{:else}
						<Select.Value {placeholder} />
					{/if}
				</span>
				{#if sizing}
					{#each sized as option (option.value)}
						{#if optionLabel}
							<span class="ui-select-sizer" aria-hidden="true">{@render optionLabel(option)}</span>
						{:else}
							<span class="ui-select-sizer" aria-hidden="true" data-words={option.label}></span>
						{/if}
					{/each}
					{#if placeholder}
						<span class="ui-select-sizer" aria-hidden="true" data-words={placeholder}></span>
					{/if}
					{#each [...new Set(sizeTo)] as words (words)}
						<span class="ui-select-sizer" aria-hidden="true" data-words={words}></span>
					{/each}
				{/if}
			</span>
			<Icon name="expand_more" size={CHOOSER_CHEVRON} />
		{/if}
	</Select.Trigger>

	<Select.Portal to={portalTo ?? undefined}>
		<PageShield up={open} {spare} />
		{#if phoneWidth.yes}
			<!-- DRESSED BY: .ui-menu (ContextMenu styles the one menu surface) -->
			<!-- DRESSED BY: .menu-sheet (ContextMenu styles the sheet every menu is at a phone width) -->
			<Select.ContentStatic
				onkeydowncapture={pinKey}
				class="ui-select-content ui-menu menu-sheet"
				onpointerdowncapture={sheet.down}
				onpointerupcapture={sheet.up}
				onclickcapture={sheet.click}
			>
				<SheetHead title={heading} live={open} onclose={shut} />
				{@render list()}
			</Select.ContentStatic>
		{:else if fromTheBar}
			<Select.Content
				forceMount
				onkeydowncapture={pinKey}
				class="ui-select-content from-bar"
				sideOffset={6}
				collisionBoundary={panel}
				collisionPadding={CLEAR_OF_EDGE}
				onmouseenter={() => onListPointer?.(true)}
				onmouseleave={() => onListPointer?.(false)}
			>
				{#snippet child({ props, wrapperProps, open: showing })}
					{#if showing}
						<div {...wrapperProps}>
							<div {...props} transition:fromBar>
								{@render list()}
							</div>
						</div>
					{/if}
				{/snippet}
			</Select.Content>
		{:else}
			<Select.Content
				onkeydowncapture={pinKey}
				class="ui-select-content"
				sideOffset={6}
				collisionBoundary={panel}
				collisionPadding={CLEAR_OF_EDGE}
				onmouseenter={() => onListPointer?.(true)}
				onmouseleave={() => onListPointer?.(false)}
			>
				{@render list()}
			</Select.Content>
		{/if}
	</Select.Portal>
</Select.Root>

{#snippet row(option: SelectOption, selected: boolean)}
	{#if preview}
		<span class="ui-select-item-preview">{@render preview(option)}</span>
	{/if}
	<span class="ui-select-item-text" class:noted={Boolean(option.note)}>
		<span class="ui-select-item-label">
			{#if optionLabel}{@render optionLabel(option)}{:else}{option.label}{/if}
		</span>
		{#if option.detail}
			<span class="ui-select-item-detail">{option.detail}</span>
		{/if}
		{#if option.note}
			<span class="ui-select-item-note">{option.note}</span>
		{/if}
	</span>
	{#if selected}<Icon name="check" size={16} />{/if}
	{#if pins && !option.unavailable}
		{@const pinned = pins.pinned(option.value)}
		<Tooltip label={pinned ? 'Unpin' : 'Pin to the top'} placement="right">
			<span
				class="ui-select-pin"
				class:pinned
				aria-hidden="true"
				onpointerdown={(event) => event.stopPropagation()}
				onpointerup={(event) => event.stopPropagation()}
				onclick={(event) => {
					event.preventDefault();
					event.stopPropagation();
					pins.toggle(option.value);
				}}
			>
				<Icon name={pinned ? 'keep' : 'keep_off'} size={16} filled={pinned} />
			</span>
		</Tooltip>
	{/if}
{/snippet}

{#snippet list()}
	{#if narrowing}
		<!-- svelte-ignore a11y_autofocus: the list opened to be typed into -->
		<div class="ui-select-filter">
			<NarrowBox
				bind:value={typed}
				label="Filter the list"
				autofocus={!phoneWidth.yes}
				onkeydown={(event) => {
					if (event.key !== 'Escape') event.stopPropagation();
				}}
			/>
		</div>
	{/if}
	<Scroller arrows>
		<Select.Viewport>
			{#each listed as option (option.value)}
				<Select.Item
					value={option.value}
					label={option.label}
					disabled={option.disabled}
					aria-disabled={option.unavailable || undefined}
					data-unavailable={option.unavailable || undefined}
					onpointerup={(event: PointerEvent) => {
						if (option.unavailable) event.preventDefault();
					}}
					class="ui-select-item"
				>
					{#snippet children({ selected, highlighted })}
						{#if option.tooltip}
							<Tooltip
								label={option.tooltip}
								placement="right"
								stretch
								shrinks
								held={keyed && highlighted}
							>
								<span class="ui-select-item-row">{@render row(option, selected)}</span>
							</Tooltip>
						{:else}
							{@render row(option, selected)}
						{/if}
					{/snippet}
				</Select.Item>
			{/each}
			{#if reveals > 0}
				<Select.Item
					value={MORE}
					label="Show {counted(reveals)} more"
					onpointerup={(event: PointerEvent) => {
						event.preventDefault();
						unfolded += reveals;
					}}
					class="ui-select-item ui-select-more"
				>
					Show {counted(reveals)} more
				</Select.Item>
			{/if}
			{#if narrowing && listed.length === 0}
				<p class="ui-select-none">No matches</p>
			{/if}
		</Select.Viewport>
	</Scroller>
{/snippet}

<style>
	:global(.ui-select-item-preview) {
		display: inline-flex;
		flex: none;
		align-items: center;
		color: var(--sift-ink-2);
	}

	.ui-select-pin {
		display: inline-flex;
		flex: none;
		margin-inline-start: auto;
		border-radius: var(--radius-sm);
		color: var(--sift-ink-3);
		opacity: 0;
		cursor: pointer;
	}

	:global(.ui-select-item:hover) .ui-select-pin,
	:global(.ui-select-item[data-highlighted]) .ui-select-pin,
	.ui-select-pin.pinned {
		opacity: 1;
	}

	.ui-select-pin.pinned {
		color: var(--foreground);
	}

	.ui-select-pin:hover {
		color: var(--foreground);
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	:global(.ui-select) {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		inline-size: auto;
		max-inline-size: 100%;
		min-block-size: var(--control-height);
		padding: 0 var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
		color: var(--foreground);
		font: var(--text-body);
		text-align: start;
		cursor: pointer;
		transition:
			border-color var(--dur-instant) var(--ease),
			background-color var(--dur-instant) var(--ease);
	}

	:global(.ui-select:hover:not(:disabled)) {
		border-color: var(--sift-line-strong);
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--sift-surface-3));
	}

	:global(.ui-select:focus-visible),
	:global(.ui-select[data-state='open']) {
		outline: none;
		border-color: transparent;
		box-shadow: var(--focus-ring);
	}

	:global(.ui-select:disabled) {
		cursor: not-allowed;
		opacity: var(--disabled-opacity);
	}

	:global(.ui-select[data-invalid]) {
		border-color: var(--sift-bad-text);
	}

	.ui-select-answers {
		display: grid;
		grid-template-columns: minmax(0, auto);
		flex: 1;
		min-inline-size: 0;
	}

	.ui-select-value,
	.ui-select-sizer {
		grid-area: 1 / 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.ui-select-sizer {
		visibility: hidden;
		pointer-events: none;
	}

	.ui-select-sizer[data-words]::before {
		content: attr(data-words);
	}

	:global(.ui-select-content) {
		animation: rise var(--dur-fast) var(--ease);
		z-index: var(--z-menu);
		min-inline-size: var(--bits-select-anchor-width);
		max-block-size: min(
			var(--bits-select-content-available-height, var(--menu-max-height)),
			var(--menu-max-height)
		);
		overflow: hidden;
		padding: var(--space-1);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-3);
	}

	:global(.ui-select-content:has(.ui-select-item-note)) {
		min-inline-size: max(var(--bits-select-anchor-width), var(--menu-bar-width));
	}

	:global(.ui-select-content.from-bar) {
		animation: none;
		min-inline-size: max(var(--bits-select-anchor-width), var(--menu-bar-width));
	}

	:global(.ui-select-content:is(.screen-box:fullscreen *)) {
		border: 1px solid var(--sift-line);
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
	}

	:global(.ui-select-item) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--menu-row-padding);
		border-radius: var(--menu-row-radius);
		font: var(--text-body);
		color: var(--sift-ink);
		cursor: pointer;
		user-select: none;
		transition: background var(--dur-instant) var(--ease);
	}

	:global(.ui-select-item[data-highlighted]) {
		background: var(--menu-row-highlight);
	}

	.ui-select-item-row {
		display: flex;
		flex: 1;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(.ui-select-item) {
			min-block-size: var(--touch-target);
		}
	}

	:global(.ui-select-item[data-disabled]),
	:global(.ui-select-item[data-unavailable]) {
		opacity: var(--disabled-opacity);
		cursor: default;
	}

	.ui-select-item-text {
		display: flex;
		flex: 1;
		min-inline-size: 0;
		align-items: baseline;
		gap: var(--space-2);
	}

	.ui-select-item-label {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.ui-select-item-text.noted {
		flex-direction: column;
		align-items: stretch;
		gap: 0;
	}

	.ui-select-item-note {
		inline-size: 0;
		min-inline-size: 100%;
		white-space: normal;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.ui-select-item-detail {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	:global(.ui-select-item[data-highlighted]) .ui-select-item-note,
	:global(.ui-select-item[data-highlighted]) .ui-select-item-detail {
		color: var(--sift-ink);
	}

	.ui-select-filter {
		padding: var(--space-2);
		margin-block-end: var(--space-1);
		border-block-end: 1px solid var(--sift-line);
	}

	:global(.ui-select-more) {
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	:global(.ui-select-more[data-highlighted]) {
		color: var(--sift-ink);
	}

	.ui-select-none {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
