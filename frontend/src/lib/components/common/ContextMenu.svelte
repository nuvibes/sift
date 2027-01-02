<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ContextMenu',
		category: 'surface',
		role: 'the menu on a right-click, a long press, or a three-dot button',
		basis: 'bits-ui:ContextMenu',
		states: ['open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { ContextMenu } from 'bits-ui';
	import Scroller from './Scroller.svelte';
	import PageShield from './PageShield.svelte';
	import { ownsTheMenu } from './menu-portal';
	import { menuClosings } from './menu-chain';
	import { escapeWhileClosing } from './menu-closing.svelte';
	import { WHOLE_MENU } from '$lib/components/common/menu-whole';
	import { phoneWidth } from './phone-width.svelte';
	import { handOn, libraryMaySee, refusesTheHold, sheetPresses, touchPress } from './menu-touch';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';

	interface Props {
		children: Snippet;
		items: Snippet;
		label?: string;
		triggerClass?: string;
		onOpenChange?: (open: boolean) => void;
		portalTo?: Element | null;
		holdOpens?: boolean;
	}

	let {
		children,
		items,
		label = 'Actions',
		triggerClass,
		onOpenChange,
		portalTo,
		holdOpens = false
	}: Props = $props();

	const closings = menuClosings();
	ownsTheMenu({ where: () => portalTo, whenClosed: closings.whenClosed, close: putAway });

	const closingMenu = escapeWhileClosing();

	let open = $state(false);

	const press = touchPress();

	const sheet = sheetPresses();

	function changed(next: boolean): void {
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

<ContextMenu.Root bind:open onOpenChange={changed} onOpenChangeComplete={closingMenu.complete}>
	<ContextMenu.Trigger class={triggerClass}>
		{#snippet child({ props })}
			<div
				{...props}
				onpointerdown={(event: PointerEvent) => {
					press.down(event);
					if (holdOpens || libraryMaySee(event)) handOn(props.onpointerdown, event);
				}}
				oncontextmenu={(event: MouseEvent) => {
					if (!holdOpens && refusesTheHold(event, press.kind)) return;
					handOn(props.oncontextmenu, event);
				}}
			>
				{@render children()}
			</div>
		{/snippet}
	</ContextMenu.Trigger>

	<ContextMenu.Portal to={portalTo ?? undefined}>
		<PageShield up={open || closingMenu.closing} />
		{#if phoneWidth.yes}
			<ContextMenu.ContentStatic
				class="ui-menu menu-sheet"
				aria-label={label}
				onpointerdowncapture={sheet.down}
				onpointerupcapture={sheet.up}
				onclickcapture={sheet.click}
			>
				<SheetHead title={label} live={open} inMenu onclose={putAway} />
				<Scroller arrows>
					{@render items()}
				</Scroller>
			</ContextMenu.ContentStatic>
		{:else}
			<ContextMenu.Content {...WHOLE_MENU} aria-label={label}>
				<Scroller arrows>
					{@render items()}
				</Scroller>
			</ContextMenu.Content>
		{/if}
	</ContextMenu.Portal>
</ContextMenu.Root>

<style>
	:global(.ui-menu) {
		z-index: var(--z-menu);
		min-inline-size: 180px;
		padding: var(--space-1);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-3);
		animation: rise var(--dur-fast) var(--ease);
	}

	:global(.ui-menu:focus-visible) {
		box-shadow: var(--elev-3);
	}

	:global(.ui-menu[data-state='closed']) {
		animation: leave var(--dur-instant) var(--ease-in) forwards;
	}

	:global(.ui-menu:is([data-bits-floating-content-wrapper] > *)) {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		max-block-size: min(
			var(--bits-floating-available-height, var(--menu-max-height)),
			var(--menu-max-height)
		);
	}

	:global(.ui-menu.whole:is([data-bits-floating-content-wrapper] > *)) {
		grid-template-rows: minmax(0, 1fr);
		max-block-size: var(--bits-floating-available-height, var(--menu-max-height));
	}

	:global(.ui-menu.menu-sheet) {
		position: fixed;
		inset-inline: 0;
		inset-block-end: 0;
		display: grid;
		grid-template-rows: auto minmax(0, 1fr);
		max-block-size: calc(100dvh - var(--window-chrome) - var(--topbar-height));
		padding: var(--space-2) calc(var(--space-2) + var(--safe-right))
			calc(var(--space-2) + var(--safe-bottom)) calc(var(--space-2) + var(--safe-left));
		border-end-start-radius: 0;
		border-end-end-radius: 0;
		border-start-start-radius: var(--radius-xl);
		border-start-end-radius: var(--radius-xl);
		overscroll-behavior: contain;
		animation: sheet-in var(--dur-base) var(--ease);
	}

	:global(.ui-menu.menu-sheet[data-state='closed']) {
		animation: sheet-out var(--dur-fast) var(--ease-in) forwards;
	}

	:global(:root[data-motion='reduce'] .ui-menu.menu-sheet) {
		animation-name: appear;
	}

	:global(:root[data-motion='reduce'] .ui-menu.menu-sheet[data-state='closed']) {
		animation-name: leave;
	}

	:global(.ui-menu.menu-sheet:has(.item[aria-haspopup='menu'][data-state='open'])) {
		opacity: 0;
		pointer-events: none;
	}

	:global(.ui-menu.menu-sheet.pushed),
	:global(.ui-menu.menu-sheet.pushed[data-state='closed']) {
		animation: none;
		overflow: clip;
	}

	:global(.ui-menu.menu-sheet.pushed > *) {
		animation: sheet-push var(--dur-base) var(--ease);
	}

	:global(:root[data-motion='reduce'] .ui-menu.menu-sheet.pushed > *) {
		animation-name: appear;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(.ui-menu .item) {
			min-block-size: var(--touch-target);
		}
	}

	:global([data-context-menu-trigger]:focus-visible) {
		box-shadow: none;
	}

	:global([data-context-menu-trigger]) {
		-webkit-touch-callout: none;
	}
</style>
