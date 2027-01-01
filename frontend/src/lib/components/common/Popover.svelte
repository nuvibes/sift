<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Popover',
		category: 'surface',
		role: 'a panel that opens from a control and floats beside it, holding a small form or a few choices',
		basis: 'bits-ui:Popover; composes:Panel',
		states: ['closed', 'open', 'on hover', 'menu shape']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { Popover } from 'bits-ui';
	import Panel from '$lib/components/common/Panel.svelte';
	import PageShield from '$lib/components/common/PageShield.svelte';
	import { fromBar, fromEdge, surface } from '$lib/shell/motion.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import { sheetPresses } from './menu-touch';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { LEAVE_MS, closesWhenThePointerLeaves } from './popover-leave.svelte';

	interface Props {
		open?: boolean;
		onOpenChange?: (open: boolean) => void;
		hover?: boolean;
		side?: 'top' | 'bottom' | 'left' | 'right';
		align?: 'start' | 'center' | 'end';
		sideOffset?: number;
		label: string;
		width?: string;
		inset?: 'sm' | 'md';
		shape?: 'panel' | 'menu';
		portalTo?: Element | null;
		fromTheBar?: boolean;
		trigger: Snippet<[{ props: Record<string, unknown> }]>;
		children: Snippet;
	}

	let {
		open = $bindable(false),
		onOpenChange,
		hover = false,
		side = 'bottom',
		align = 'end',
		sideOffset = 8,
		label,
		width = '320px',
		inset = 'md',
		shape = 'panel',
		portalTo = null,
		fromTheBar = false,
		trigger,
		children
	}: Props = $props();

	const sheet = sheetPresses();

	const arrives = (node: Element) => (fromTheBar ? fromBar(node) : surface(node));
	$effect(() => {
		if (!open) sheet.reset();
	});

	let panelBox = $state<HTMLElement | null>(null);
	let triggerId: string | null = null;
	let asked = $state(false);
	$effect(() => {
		if (!open) asked = false;
	});
	closesWhenThePointerLeaves({
		open: () => open,
		hover: () => hover,
		asked: () => asked,
		panel: () => panelBox,
		trigger: () => (triggerId ? document.getElementById(triggerId) : null),
		close: shut
	});

	function shut(): void {
		open = false;
		onOpenChange?.(false);
	}

	closesOnBack({ open: () => open, close: shut });

	function noted(props: Record<string, unknown>): Record<string, unknown> {
		triggerId = typeof props.id === 'string' ? props.id : null;
		const pressed = props.onclick as ((event: MouseEvent) => void) | undefined;
		return {
			...props,
			onclick: (event: MouseEvent) => {
				pressed?.(event);
				queueMicrotask(() => (asked = open));
			}
		};
	}
</script>

<Popover.Root bind:open {onOpenChange}>
	<Popover.Trigger openOnHover={hover} openDelay={0} closeDelay={LEAVE_MS}>
		{#snippet child({ props })}
			{@render trigger({ props: noted(props) })}
		{/snippet}
	</Popover.Trigger>

	<Popover.Portal to={portalTo ?? undefined}>
		<PageShield up={open && !hover} />
		{#if phoneWidth.yes}
			<!-- DRESSED BY: .ui-menu (ContextMenu styles the one menu surface) -->
			<!-- DRESSED BY: .menu-sheet (ContextMenu styles the sheet every menu is at a phone width) -->
			<Popover.ContentStatic forceMount>
				{#snippet child({ props, open: showing })}
					{#if showing}
						<div
							{...props}
							class="ui-menu menu-sheet"
							role="dialog"
							aria-label={label}
							onpointerdowncapture={sheet.down}
							onpointerupcapture={sheet.up}
							onclickcapture={sheet.click}
							out:fromEdge
						>
							<SheetHead title={label} live={open} onclose={shut} />
							<Scroller>
								<div class="sheet-body" class:rows={shape === 'menu'}>
									<PressSize size={undefined}>{@render children()}</PressSize>
								</div>
							</Scroller>
						</div>
					{/if}
				{/snippet}
			</Popover.ContentStatic>
		{:else}
			<Popover.Content forceMount {side} {sideOffset} {align}>
				{#snippet child({ props, wrapperProps, open: showing })}
					{#if showing}
						<div {...wrapperProps}>
							<div
								{...props}
								class="popover-panel"
								bind:this={panelBox}
								role="dialog"
								aria-label={label}
								style:inline-size={width}
								transition:arrives
							>
								<Panel
									inset={shape === 'menu' ? 'xs' : inset}
									corner={shape === 'menu' ? 'lg' : 'md'}
									elevated
								>
									<PressSize size={undefined}>{@render children()}</PressSize>
								</Panel>
							</div>
						</div>
					{/if}
				{/snippet}
			</Popover.Content>
		{/if}
	</Popover.Portal>
</Popover.Root>

<style>
	.popover-panel {
		z-index: var(--z-menu);
	}

	.sheet-body {
		padding: var(--space-2) var(--space-2) var(--space-3);
	}

	.sheet-body.rows {
		padding: 0;
	}
</style>
