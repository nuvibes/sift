<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Toaster',
		category: 'surface',
		role: 'the queue of short messages and the live region that announces them',
		basis: 'own',
		states: ['info', 'ok', 'bad']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: one of these exists, in the layout, for the whole app. Importing it into
	the gallery would draw every message twice; the toasts section fires a real one. */
	/* WHY NOT BITS-UI: bits-ui has no toast. What is here is a live region and a queue: announcement order and
	how long a message stays, neither of which is a widget. */
	import Icon from '$lib/components/Icon.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import { reflow, surface } from '$lib/shell/motion.svelte';
	import HistorySentence from './HistorySentence.svelte';
	import { givePressSize } from './press-size';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { IconName } from '$lib/design/icons';
	import type { Toast, ToastTone } from '$lib/shell/toasts.svelte';
	import { finishedDownloads } from '$lib/shell/toasts-downloads.svelte';
	import { benchmarkRun } from '$lib/shell/toasts-benchmark.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';

	/* A finished download is said here on every screen, once an admin is signed in. */
	$effect(() => finishedDownloads.follow(session.adminUnlocked));
	/* The first-folder benchmark: that it runs, and what it set, in every admin window. */
	$effect(() => benchmarkRun.follow(session.adminUnlocked));

	/* Where `Problem`'s link goes. A toast's own action, where it has one, is kept instead. */
	function actionOf(toast: Toast): Toast['action'] {
		const { reference } = toast;
		if (toast.action || reference === undefined || !session.isAdmin) return toast.action;
		return {
			label: 'Open the log',
			run: () => openSettings('logs', 'activity.log.lines', undefined, reference)
		};
	}

	/* A toast is itself small: a press in its sentence is the small one (`press-size`). */
	givePressSize('small');

	const GLYPH: Record<ToastTone, IconName> = {
		info: 'info',
		success: 'check',
		error: 'error'
	};
</script>

<!-- Named by what it acts on, so stacked buttons can be told apart. -->
{#snippet press(toast: Toast, action: NonNullable<Toast['action']>)}
	<button
		class="action"
		aria-label="{action.label}: {toast.message}"
		onclick={() => {
			action.run();
			toasts.dismiss(toast.id);
		}}
	>
		{action.label}
	</button>
{/snippet}

<!-- Rendered once, by the layout; polite, since these report what already happened. -->
<div class="toaster" role="status" aria-live="polite">
	{#each toasts.items as toast (toast.id)}
		{@const action = actionOf(toast)}
		<!-- A reference is one long word, and is read out or copied whole: a press beside the words
		leaves it too little room at any width, so it goes under them. -->
		{@const under = toast.reference !== undefined}
		<!--
		They rise in and fade out, as every small surface does: a toast carries the only Undo.
		-->
		<!-- Pointing at a toast, or focusing inside it, stops its clock; release hands back exactly
		the time that was left (`hold`, `release`). -->

		<!-- svelte-ignore a11y_no_static_element_interactions: nothing here is OPERATED by a
			pointer; the handlers stop a clock. -->
		<div
			class="toast {toast.tone}"
			class:fault={under}
			transition:surface
			animate:reflow
			onpointerenter={() => toasts.hold(toast.id)}
			onpointerleave={() => toasts.release(toast.id)}
			onfocusin={() => toasts.hold(toast.id)}
			onfocusout={() => toasts.release(toast.id)}
		>
			<!-- The toast's mark, or its tone's; the wrapper is what scoped CSS can reach. -->
			<span class="mark" class:fetching={toast.icon === 'download'}>
				<Icon name={toast.icon ?? GLYPH[toast.tone]} size={16} />
			</span>
			<!-- The bar sits under the words, so the row keeps its shape. -->
			<span class="message">
				<!-- The runs as a History line draws them: a thing it names is the way to it. -->
				<span><HistorySentence pieces={toast.pieces} /></span>
				{#if toast.progress}
					<ProgressBar
						value={toast.progress.value}
						max={toast.progress.max}
						label={toast.message}
					/>
				{/if}
				{#if action && under}
					{@render press(toast, action)}
				{/if}
			</span>

			{#if action && !under}
				{@render press(toast, action)}
			{/if}

			<!-- The x hides the toast, or stops the work where the toast reports some. -->
			<button
				class="close"
				aria-label="{toast.close?.label ?? 'Dismiss'}: {toast.message}"
				onclick={() => (toast.close ? toast.close.run() : toasts.dismiss(toast.id))}
			>
				<Icon name="close" size={16} />
			</button>
		</div>
	{/each}
</div>

<style>
	/* The download arrow travels down and fades, never turning, so it always says "down"
	   (`fetching`). Reduced motion holds it still. */
	.mark {
		display: inline-flex;
		flex: none;
	}

	.mark.fetching {
		animation: fetching var(--dur-loop) var(--ease) infinite;
	}

	:global(:root[data-motion='reduce']) .mark.fetching {
		animation: none;
	}

	.toaster {
		position: fixed;
		right: var(--space-4);
		/* Above the Audio player and the selection bar, and what they stand on (`foot-stack`). */
		--over: calc(var(--foot-under-toasts, 0px) + var(--foot-stands, 0) * var(--page-foot, 0px));
		bottom: calc(var(--space-4) + var(--over));
		z-index: var(--z-toast);
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		/* The strip is only a place to put them. Clicks go to the page underneath it. */
		pointer-events: none;
	}

	:global(:root:has(.frame > .frame-footer)) .toaster {
		--page-foot: var(--page-footer-height);
	}

	.toast {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		max-inline-size: 380px;
		padding: var(--space-3) var(--space-4);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
		box-shadow: var(--elev-2);
		font: var(--text-body);
		color: var(--sift-ink);
		pointer-events: auto;
	}

	.toast.success {
		color: var(--sift-ok);
	}

	.toast.error {
		color: var(--sift-bad-text);
	}

	/* The tone colours the glyph, not the words. */
	.message {
		flex: 1;
		display: grid;
		gap: var(--space-2);
		color: var(--sift-ink);
		/* min 0 and anywhere, so a long filename wraps whole inside the toast, never cut. */
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.action {
		flex: none;
		justify-self: start;
		border: 0;
		padding: 0;
		background: none;
		color: var(--sift-accent-text);
		font: var(--text-label);
		cursor: pointer;
	}

	.close {
		flex: none;
		display: flex;
		border: 0;
		padding: 0;
		background: none;
		color: var(--sift-ink-3);
		cursor: pointer;
		border-radius: var(--radius-sm);
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	/* A ground as well as ink: the one control on a toast. */
	.close:hover {
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	/* A finger's reach around the cross on a phone, through Pressable's ring. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.close {
			position: relative;
		}

		.close::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	/* Above the tabs, which are the bottom of the screen on a phone. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.toaster {
			right: var(--space-3);
			left: var(--space-3);
			bottom: calc(56px + var(--space-3) + var(--over));
		}

		/* A sheet from the foot stands where the messages do, and over them: they go to the top
		   of the screen, above it and its shade, while one is up. */
		:global(:root:has(.menu-sheet:not([data-state='closed']))) .toaster {
			bottom: auto;
			top: calc(var(--window-chrome) + var(--space-2));
			z-index: calc(var(--z-menu) + 1);
		}

		.toast {
			max-inline-size: none;
		}

		/* On the narrowest phone the column beside the mark is still short of a reference: the
		   words are the problem line's size, and every line after the first starts under the mark. */
		.toast.fault {
			align-items: flex-start;
			font: var(--text-body-sm);
		}

		.toast.fault .message {
			margin-inline-start: calc(-1 * (var(--space-4) + var(--space-3)));
			text-indent: calc(var(--space-4) + var(--space-3));
		}
	}
</style>
