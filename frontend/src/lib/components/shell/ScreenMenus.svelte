<script lang="ts">
	/* WHY NO HOVER: these rows ARE the shared button, dressed. */
	/* NOT ON THE GALLERY: this reads what the screen underneath has published into the screen-bar store and draws triggers for it; a second live copy would draw the app twice. */

	/* WHY NOT BITS-UI: the library's NavigationMenu is the right shape for this and the wrong mechanics: its content is positioned, and a menu here pushes the screen down. */

	import Button from '$lib/components/common/Button.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { sortIcon } from '$lib/grid/sort-state.svelte';
	import { rail } from './rail-state.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { keystrokeIsUnanswered } from '$lib/shell/layers';
	import { sentenceOf } from '$lib/tips/hints';
	import {
		FILTERS_PANEL,
		NOT_HERE,
		SORT_MENU,
		ableTo,
		filterNamed,
		filtersSaid,
		ordersOffered,
		screenBar,
		whyNot
	} from './screen-bar.svelte';
	import { stage } from './stage.svelte';

	const tools = $derived(screenBar.tools);

	const inTheFilledBox = $derived(stage.whatFillsTheWindow);

	const labelSide = $derived<'top' | 'bottom'>(stage.filling ? 'top' : 'bottom');

	const hangsFromTheBar = $derived(!stage.filling);

	const leading = $derived((tools.panels ?? []).filter((one) => one.lead && !one.atTheTop));

	const filterable = $derived(ableTo(tools.filterable));
	const filtersOn = $derived(filterable ? screenBar.filtersOn : null);
	const sorts = $derived(ordersOffered(tools.sorts));
	const sortable = $derived(sorts.length > 0);
	const noOrders = $derived(typeof tools.sorts === 'string' ? tools.sorts : NOT_HERE.sort);

	const order = $derived(tools.sort ?? sorts[0]?.value);

	const ordering = $derived(sortable && screenBar.open === SORT_MENU);

	let pending: ReturnType<typeof setTimeout> | null = null;

	function dwell(): number {
		if (typeof getComputedStyle === 'undefined') return 180;
		const said = getComputedStyle(document.documentElement).getPropertyValue('--hover-intent');
		const ms = Number.parseFloat(said);
		return Number.isFinite(ms) && ms > 0 ? ms : 180;
	}

	let pendingFor: string | null = null;

	let parked = false;

	let row: HTMLElement | null = $state(null);

	$effect(() => {
		void rail.collapsed;
		if (!started) {
			started = true;
			return;
		}
		parked = true;
	});

	let started = false;

	$effect(() => {
		screenBar.triggers = row;
		return () => {
			if (screenBar.triggers === row) screenBar.triggers = null;
		};
	});

	// quirk: A browser fires enter and leave events for an element that slides under or off a still pointer
	function trackPointer(event: MouseEvent) {
		if (!parked || row === null) return;
		const box = row.getBoundingClientRect();
		const outside =
			event.clientX < box.left ||
			event.clientX > box.right ||
			event.clientY < box.top ||
			event.clientY > box.bottom;
		if (outside) parked = false;
	}

	function cancel() {
		if (pending === null) return;
		clearTimeout(pending);
		pending = null;
		pendingFor = null;
	}

	function openAfterDwell(id: string) {
		if (pendingFor === id) return;
		if (screenBar.open === id) {
			cancel();
			screenBar.stillHere();
			return;
		}
		if (parked) return;
		cancel();
		pendingFor = id;
		pending = setTimeout(() => {
			pending = null;
			pendingFor = null;
			screenBar.showByHover(id);
		}, dwell());
	}

	function pinTheList(event: PointerEvent, id: string) {
		if (event.button !== 0 || event.ctrlKey || event.pointerType === 'touch') return;
		if (!screenBar.pin(id)) return;
		cancel();
		event.preventDefault();
		event.stopPropagation();
	}

	function press(id: string) {
		cancel();
		screenBar.toggle(id);
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape' || screenBar.open === null) return;
		if (!keystrokeIsUnanswered(event)) return;
		cancel();
		screenBar.close();
		event.preventDefault();
	}
</script>

<svelte:window {onkeydown} onmousemovecapture={trackPointer} />

<div
	class="menus"
	bind:this={row}
	onmouseenter={() => screenBar.stillHere()}
	onmouseleave={() => {
		cancel();
		screenBar.leaving();
	}}
	role="group"
	aria-label="What is on screen"
>
	<Hint
		heading="Filter"
		sentence={filterable
			? filtersSaid(filtersOn)
			: sentenceOf(whyNot(tools.filterable, NOT_HERE.filter))}
		placement={labelSide}
	>
		<Button
			tone="ghost"
			icon="filter_alt"
			data-tip="filter"
			aria-label={filterNamed('Filter', filtersOn)}
			inUse={filtersOn !== null}
			disabled={!filterable}
			pressed={filterable && screenBar.open === FILTERS_PANEL}
			aria-expanded={filterable ? screenBar.open === FILTERS_PANEL : undefined}
			onmousemove={() => filterable && openAfterDwell(FILTERS_PANEL)}
			onfocus={() => cancel()}
			onclick={() => press(FILTERS_PANEL)}
		/>
	</Hint>

	<Hint heading="Sort by" sentence={sortable ? '' : sentenceOf(noOrders)} placement={labelSide}>
		<span
			class="order"
			onmousemove={() => sortable && openAfterDwell(SORT_MENU)}
			onmouseleave={() => cancel()}
			onpointerdown={() => cancel()}
			onpointerdowncapture={(event) => pinTheList(event, SORT_MENU)}
			role="none"
		>
			<Select
				value={order}
				options={sorts}
				label="Sort by"
				spare={row}
				icon="sort"
				class="bare"
				disabled={!sortable}
				open={ordering}
				portalTo={inTheFilledBox}
				fromTheBar={hangsFromTheBar}
				onValueChange={(next) => tools.onSort?.(next)}
				onAction={(next) => tools.onSort?.(next)}
				onListPointer={(inside) => (inside ? screenBar.stillHere() : screenBar.leaving())}
				onOpenChange={(open) => {
					if (!open && screenBar.open === SORT_MENU) screenBar.close();
					if (open && screenBar.open !== SORT_MENU) screenBar.show(SORT_MENU);
				}}
			>
				{#snippet preview(option)}
					{@const mark = sortIcon(option.value)}
					{#if mark}<Icon name={mark} size={16} />{/if}
				{/snippet}
			</Select>
		</span>
	</Hint>

	{#each tools.menus ?? [] as menu (menu.id)}
		<Tooltip label={menu.label} placement={labelSide}>
			<span
				class="order"
				onmousemove={() => openAfterDwell(menu.id)}
				onmouseleave={() => cancel()}
				onpointerdown={() => cancel()}
				onpointerdowncapture={(event) => pinTheList(event, menu.id)}
				role="none"
			>
				<Select
					value={menu.value}
					options={menu.options}
					label={menu.label}
					spare={row}
					icon={menu.icon}
					class="bare"
					preview={menu.preview}
					open={screenBar.open === menu.id}
					portalTo={inTheFilledBox}
					fromTheBar={hangsFromTheBar}
					onValueChange={(next) => menu.onChoose(next)}
					onListPointer={(inside) => (inside ? screenBar.stillHere() : screenBar.leaving())}
					onOpenChange={(open) => {
						if (!open && screenBar.open === menu.id) screenBar.close();
						if (open && screenBar.open !== menu.id) screenBar.show(menu.id);
					}}
				/>
			</span>
		</Tooltip>
	{/each}

	{#each leading as one (one.id)}
		<Tooltip label={one.label} placement={labelSide}>
			<Button
				tone="ghost"
				icon={one.icon}
				aria-label={one.label}
				pressed={screenBar.open === one.id}
				aria-expanded={screenBar.open === one.id}
				onmousemove={() => openAfterDwell(one.id)}
				onfocus={() => cancel()}
				onclick={() => press(one.id)}
			/>
		</Tooltip>
	{/each}
</div>

<style>
	.menus {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.menus :global(.ui-select.bare) {
		inline-size: var(--control-height);
		block-size: var(--control-height);
		min-block-size: var(--control-height);
		justify-content: center;
		padding: 0;
		border: 0;
		border-radius: var(--radius-md);
		background: none;
		color: var(--sift-ink-2);
	}

	.menus :global(.ui-select.bare:hover:not(:disabled)) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
		color: var(--sift-ink);
	}

	.menus :global(.ui-select.bare[data-state='open']) {
		border: 0;
		box-shadow: none;
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	.menus :global(.ui-select.bare:disabled) {
		opacity: 0.5;
	}

	.order {
		display: inline-flex;
	}
</style>
