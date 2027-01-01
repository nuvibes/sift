<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Modal',
		category: 'surface',
		role: 'the one dialog: veil, trapped focus, Escape closes or steps back, focus returns',
		basis: 'bits-ui:Dialog; bits-ui:AlertDialog',
		states: ['dialog', 'alert']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { AlertDialog, Dialog } from 'bits-ui';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { arrive, fromEdge, veil } from '$lib/shell/motion.svelte';
	import { dialogs } from '$lib/tips/dialogs.svelte';
	import Scroller from './Scroller.svelte';
	import SheetHead from './SheetHead.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import { givePressSize } from './press-size';
	import { enterPresses } from './enter-presses';

	givePressSize(undefined);

	type Answer = typeof Dialog.Close;

	interface Props {
		open?: boolean;
		title: string;
		description?: string | Snippet;
		sheetClass?: string;
		descriptionClass?: string;
		insistent?: boolean;
		sheet?: HTMLElement | null;
		scrolls?: boolean;
		bleed?: boolean;
		footer?: Snippet<[{ Cancel: Answer; Act: Answer }]>;
		onOpenChange?: (open: boolean) => void;
		onback?: () => void;
		held?: boolean;
		onOpenAutoFocus?: (event: Event) => void;
		children: Snippet<[{ Cancel: Answer; Act: Answer }]>;
		portalTo?: Element | null;
	}

	let {
		open = $bindable(false),
		title,
		description,
		sheetClass,
		descriptionClass,
		insistent = false,
		bleed = false,
		scrolls = !bleed,
		sheet = $bindable(null),
		footer,
		onOpenChange,
		onback,
		held = false,
		onOpenAutoFocus,
		children,
		portalTo
	}: Props = $props();

	const Parts = $derived(insistent ? AlertDialog : Dialog);

	const Cancel: Answer = $derived(insistent ? AlertDialog.Cancel : Dialog.Close);
	const Act: Answer = $derived(insistent ? AlertDialog.Action : Dialog.Close);

	function escaped(event: KeyboardEvent) {
		if (!onback && !held) return;
		event.preventDefault();
		if (!held) onback?.();
	}

	const fromFoot = $derived(phoneWidth.yes && !bleed);

	function comes(node: Element) {
		return fromFoot ? fromEdge(node) : arrive(node, { pace: 'base', scale: 0.96 });
	}

	function shut(): void {
		open = false;
		onOpenChange?.(false);
	}

	closesOnBack({
		open: () => open,
		close: () => {
			if (!held) (onback ?? shut)();
		}
	});

	function arrived(event: Event): void {
		onOpenAutoFocus?.(event);
		if (event.defaultPrevented || !fromFoot || !sheet?.querySelector('input[type="search"]'))
			return;
		event.preventDefault();
		sheet.focus();
	}

	const written = $derived(typeof description === 'function');

	$effect(() => (sheet ? dialogs.opened(sheet) : undefined));

	$effect(() => {
		const drawn = sheet;
		if (!drawn) return;
		const pressed = (event: KeyboardEvent) => enterPresses(event, drawn);
		drawn.addEventListener('keydown', pressed);
		return () => drawn.removeEventListener('keydown', pressed);
	});
</script>

<Parts.Root bind:open {onOpenChange}>
	<Parts.Portal to={portalTo ?? undefined}>
		<Parts.Overlay forceMount>
			{#snippet child({ props, open: showing })}
				{#if showing}<div {...props} class="veil" transition:veil></div>{/if}
			{/snippet}
		</Parts.Overlay>

		<Parts.Content
			forceMount
			interactOutsideBehavior={held ? 'ignore' : 'close'}
			onEscapeKeydown={escaped}
			onOpenAutoFocus={arrived}
		>
			{#snippet child({ props, open: showing })}
				{#if showing}
					<div
						{...props}
						bind:this={sheet}
						class="sheet {sheetClass ?? ''}"
						class:bleed
						class:from-foot={fromFoot}
						{...fromFoot ? { tabindex: -1 } : {}}
						transition:comes
					>
						{#if fromFoot}
							<SheetHead {title} live={open} {held} onclose={shut} {heading} />
						{:else}
							{@render heading()}
						{/if}
						{#if description !== undefined}
							<Parts.Description class="consequence {descriptionClass ?? ''}">
								{#if written}
									{@render (description as Snippet)()}
								{:else}
									{description}
								{/if}
							</Parts.Description>
						{/if}

						{#if scrolls}
							<div class="sheet-scroll">
								<Scroller viewportClass="sheet-scroll-view">
									{@render children({ Cancel, Act })}
								</Scroller>
							</div>
						{:else}
							{@render children({ Cancel, Act })}
						{/if}

						{#if footer}
							<div class="sheet-foot">{@render footer({ Cancel, Act })}</div>
						{/if}
					</div>
				{/if}
			{/snippet}
		</Parts.Content>
	</Parts.Portal>
</Parts.Root>

{#snippet heading()}
	<Parts.Title class="title">{title}</Parts.Title>
{/snippet}

<style>
	.sheet > :global(.title),
	.sheet > :global(.consequence) {
		overflow-wrap: anywhere;
	}

	.sheet.from-foot {
		inset: auto 0 0;
		translate: none;
		inline-size: 100%;
		--sheet-clear: calc(var(--topbar-height) + var(--safe-top));
		padding: var(--space-2) calc(var(--space-4) + var(--safe-right))
			calc(var(--space-4) + var(--safe-bottom)) calc(var(--space-4) + var(--safe-left));
		border-end-start-radius: 0;
		border-end-end-radius: 0;
	}

	.sheet.from-foot:focus-visible {
		box-shadow: var(--elev-3);
	}

	.sheet.from-foot :global(.menu-sheet-head > .whose) {
		padding-inline-start: 0;
	}
</style>
