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
	/* The app's one dialog. `insistent` takes the alert role; both flavours close on a click
	   outside, since no dialog's dismissing half is destructive. forceMount, to be seen leaving. */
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

	/* A dialog's presses are the default size, whatever the row that opened it gave. */
	givePressSize(undefined);

	/* Both flavours' answer controls share one props type, so either pair can be handed down. */
	type Answer = typeof Dialog.Close;

	interface Props {
		open?: boolean;
		/** What the sheet is, in a heading. Named, never "Are you sure?". */
		title: string;
		/** The sentence under the heading: what this is about or what is about to happen. */
		description?: string | Snippet;
		/** Anything the sheet's own stylesheet needs to reach it by, beside the shared `sheet`. */
		sheetClass?: string;
		/** Anything the description needs beyond the shared one, for a sheet that dresses it. */
		descriptionClass?: string;
		/** The alert role: a destructive question or a credential box. */
		insistent?: boolean;
		/** The element the sheet is drawn on, for a caller that has to animate it. */
		sheet?: HTMLElement | null;
		/** The body is the one scrolling region; off for a body that scrolls its own regions. */
		scrolls?: boolean;
		/** Fill the screen for a picture: no card, a heading for assistive technology only. */
		bleed?: boolean;
		/** The buttons at the foot, kept out of the scroll. */
		footer?: Snippet<[{ Cancel: Answer; Act: Answer }]>;
		onOpenChange?: (open: boolean) => void;
		/** Escape calls this instead of closing, to pop a step; pass the step's own Back. */
		onback?: () => void;
		/** Stays up while its work runs: neither Escape nor a press outside closes it. */
		held?: boolean;
		/** Where focus lands on open; a plain `autofocus` loses to the library's. */
		onOpenAutoFocus?: (event: Event) => void;
		/** The contents, handed the two buttons wired into the dialog's own dismiss. */
		children: Snippet<[{ Cancel: Answer; Act: Answer }]>;
		/** Where the sheet is drawn: the filled box while a screen fills the window, as `ContextMenu`. */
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

	/* The two flavours resolved to one set of parts, so the markup is written once. */
	const Parts = $derived(insistent ? AlertDialog : Dialog);

	/* A plain sheet's buttons are the library's close control, which closes and nothing else. */
	const Cancel: Answer = $derived(insistent ? AlertDialog.Cancel : Dialog.Close);
	const Act: Answer = $derived(insistent ? AlertDialog.Action : Dialog.Close);

	/* Escape is prevented so the sheet stays up while `onback` pops a step. */
	function escaped(event: KeyboardEvent) {
		if (!onback && !held) return;
		event.preventDefault();
		if (!held) onback?.();
	}

	/* At a phone's width a dialog is a sheet from the foot; a picture still fills the screen. */
	const fromFoot = $derived(phoneWidth.yes && !bleed);

	function comes(node: Element) {
		return fromFoot ? fromEdge(node) : arrive(node, { pace: 'base', scale: 0.96 });
	}

	function shut(): void {
		open = false;
		onOpenChange?.(false);
	}

	/* A phone's Back does as Escape does: nothing while held, a step back where there is one. */
	closesOnBack({
		open: () => open,
		close: () => {
			if (!held) (onback ?? shut)();
		}
	});

	/* A phone's keyboard would cover the list a search box narrows, so there the box waits. */
	function arrived(event: Event): void {
		onOpenAutoFocus?.(event);
		if (event.defaultPrevented || !fromFoot || !sheet?.querySelector('input[type="search"]'))
			return;
		event.preventDefault();
		sheet.focus();
	}

	/** Whether the sentence was written as markup rather than passed as a string. */
	const written = $derived(typeof description === 'function');

	$effect(() => (sheet ? dialogs.opened(sheet) : undefined));

	/* Enter in a one-line box presses the sheet's one act (`enterPresses`); a form inside answers
	   its own Enter, and a box that acts on Enter itself takes the key first. */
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

						<!--
						The only scrolling region: a grid row, because a scroller must be told its
						height.
						-->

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
	/* A long unbroken name wraps anywhere, uncut, in every sheet's heading and sentence. */
	.sheet > :global(.title),
	.sheet > :global(.consequence) {
		overflow-wrap: anywhere;
	}

	/* From the foot, the window's width, clear of the top bar, a phone's home bar and its notch. */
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

	/* The sheet takes the focus itself where its box waits; the ring is for what is in it. */
	.sheet.from-foot:focus-visible {
		box-shadow: var(--elev-3);
	}

	/* The title lines up with the sheet's own words. */
	.sheet.from-foot :global(.menu-sheet-head > .whose) {
		padding-inline-start: 0;
	}
</style>
