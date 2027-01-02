<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'MenuButton',
		category: 'surface',
		role: 'a button that opens a dropdown of rows',
		basis: 'bits-ui:DropdownMenu',
		states: ['closed', 'open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* DRESSED BY: .ui-menu (ContextMenu styles the surface every menu in the app is drawn on: this */
	/* DRESSED BY: .menu-sheet (ContextMenu styles the sheet every menu is at a phone width) */
	/* WHY NOT BITS-UI: this IS bits-ui's DropdownMenu. */

	import type { Snippet } from 'svelte';
	import { DropdownMenu } from 'bits-ui';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import PageShield from '$lib/components/common/PageShield.svelte';
	import { ownsTheMenu } from '$lib/components/common/menu-portal';
	import { menuClosings } from '$lib/components/common/menu-chain';
	import { pressSize, pressSizeFor } from '$lib/components/common/press-size';
	import { escapeWhileClosing } from '$lib/components/common/menu-closing.svelte';
	import {
		CHOOSER_MENU,
		WHOLE_MENU,
		chooserSide,
		rootLength,
		sheetCeiling
	} from '$lib/components/common/menu-whole';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { sheetPresses } from '$lib/components/common/menu-touch';
	import SheetHead from '$lib/components/common/SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		label: string;
		words?: string;
		disabled?: boolean;
		scrolls?: boolean;
		sideOffset?: number;
		side?: 'top' | 'bottom' | 'left' | 'right';
		portalTo?: Element | null;
		under?: Element | null;
		open?: boolean;
		onOpenChange?: (open: boolean) => void;
		trigger?: Snippet<[{ props: Record<string, unknown> }]>;
		children: Snippet;
	}

	let {
		label,
		words,
		disabled = false,
		scrolls = true,
		sideOffset = 0,
		side,
		portalTo = null,
		under = null,
		open = $bindable(false),
		onOpenChange,
		trigger,
		children
	}: Props = $props();

	const given = pressSize();
	const dots = $derived(pressSizeFor(given));

	const closings = menuClosings();
	ownsTheMenu({ where: () => portalTo, whenClosed: closings.whenClosed, close: putAway });

	const closingMenu = escapeWhileClosing();

	const sheet = sheetPresses();

	let door = $state<HTMLElement | null>(null);
	let placed = $state<'top' | 'bottom' | undefined>(undefined);

	function placeChooser(): 'top' | 'bottom' | undefined {
		if (side || scrolls || !door) return undefined;
		const box = door.getBoundingClientRect();
		return chooserSide({
			top: box.top,
			bottom: box.bottom,
			window: window.innerHeight,
			chrome: rootLength('--window-chrome', 0),
			ceiling: rootLength('--menu-max-height', Infinity)
		});
	}

	let capped = $state<string | undefined>(undefined);

	function capOfTheSheet(): string | undefined {
		if (!under) return undefined;
		const tall = sheetCeiling({
			bottom: under.getBoundingClientRect().bottom,
			window: window.innerHeight,
			row: rootLength('--touch-target', 44)
		});
		return `max-block-size: ${tall}px; overflow-y: auto;`;
	}

	function changed(next: boolean): void {
		if (next) placed = placeChooser();
		if (next) capped = capOfTheSheet();
		open = next;
		sheet.reset();
		closingMenu.changed(next);
		onOpenChange?.(next);
		if (!next) closings.closed();
	}

	function putAway(): void {
		changed(false);
	}

	closesOnBack({ open: () => open, close: putAway });
</script>

<DropdownMenu.Root bind:open onOpenChange={changed} onOpenChangeComplete={closingMenu.complete}>
	{#if trigger}
		<DropdownMenu.Trigger {disabled} bind:ref={door}>
			{#snippet child({ props })}
				{@render trigger({ props })}
			{/snippet}
		</DropdownMenu.Trigger>
	{:else if words}
		<DropdownMenu.Trigger {disabled} bind:ref={door}>
			{#snippet child({ props })}
				<Button {...props} trailing="expand_more">{words}</Button>
			{/snippet}
		</DropdownMenu.Trigger>
	{:else}
		<Tooltip {label}>
			<DropdownMenu.Trigger
				class="more menu-dots {dots}"
				aria-label={label}
				{disabled}
				bind:ref={door}
			>
				<Icon name="more_vert" size={18} />
			</DropdownMenu.Trigger>
		</Tooltip>
	{/if}
	<DropdownMenu.Portal to={portalTo ?? undefined}>
		<PageShield up={open || closingMenu.closing} />
		{#if phoneWidth.yes}
			<DropdownMenu.ContentStatic
				class="ui-menu menu-sheet"
				style={capped}
				aria-label={label}
				onpointerdowncapture={sheet.down}
				onpointerupcapture={sheet.up}
				onclickcapture={sheet.click}
			>
				<SheetHead title={label} live={open} inMenu onclose={putAway} />
				{#if scrolls}
					<Scroller arrows>
						{@render children()}
					</Scroller>
				{:else}
					{@render children()}
				{/if}
			</DropdownMenu.ContentStatic>
		{:else}
			<DropdownMenu.Content
				{...scrolls ? WHOLE_MENU : CHOOSER_MENU}
				aria-label={label}
				{sideOffset}
				{...(side ?? placed) ? { side: side ?? placed } : {}}
			>
				{#if scrolls}
					<Scroller arrows>
						{@render children()}
					</Scroller>
				{:else}
					{@render children()}
				{/if}
			</DropdownMenu.Content>
		{/if}
	</DropdownMenu.Portal>
</DropdownMenu.Root>

<style>
	:global(button.more.menu-dots) {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--control-height);
		block-size: var(--control-height);
		padding: 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--sift-ink-2);
		cursor: pointer;
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	:global(button.more.menu-dots.small) {
		inline-size: var(--control-height-sm);
		block-size: var(--control-height-sm);
	}

	:global(button.more.menu-dots:hover:not(:disabled)) {
		color: var(--hover-ink);
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	:global(button.more.menu-dots:active:not(:disabled)),
	:global(button.more.menu-dots[data-state='open']) {
		color: var(--hover-ink);
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), transparent);
	}

	:global(button.more.menu-dots:disabled) {
		opacity: var(--disabled-opacity);
		cursor: default;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(button.more.menu-dots) {
			inline-size: var(--touch-target);
			block-size: var(--touch-target);
		}
	}
</style>
