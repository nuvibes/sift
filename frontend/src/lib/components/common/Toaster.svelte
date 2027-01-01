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
	/* NOT ON THE GALLERY: one of these exists, in the layout, for the whole app. */
	/* WHY NOT BITS-UI: bits-ui has no toast. */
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

	$effect(() => finishedDownloads.follow(session.adminUnlocked));
	$effect(() => benchmarkRun.follow(session.adminUnlocked));

	function actionOf(toast: Toast): Toast['action'] {
		const { reference } = toast;
		if (toast.action || reference === undefined || !session.isAdmin) return toast.action;
		return {
			label: 'Open the log',
			run: () => openSettings('logs', 'activity.log.lines', undefined, reference)
		};
	}

	givePressSize('small');

	const GLYPH: Record<ToastTone, IconName> = {
		info: 'info',
		success: 'check',
		error: 'error'
	};
</script>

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

<div class="toaster" role="status" aria-live="polite">
	{#each toasts.items as toast (toast.id)}
		{@const action = actionOf(toast)}
		{@const under = toast.reference !== undefined}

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
			<span class="mark" class:fetching={toast.icon === 'download'}>
				<Icon name={toast.icon ?? GLYPH[toast.tone]} size={16} />
			</span>
			<span class="message">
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
		--over: calc(var(--foot-under-toasts, 0px) + var(--foot-stands, 0) * var(--page-foot, 0px));
		bottom: calc(var(--space-4) + var(--over));
		z-index: var(--z-toast);
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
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

	.message {
		flex: 1;
		display: grid;
		gap: var(--space-2);
		color: var(--sift-ink);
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

	.close:hover {
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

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

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.toaster {
			right: var(--space-3);
			left: var(--space-3);
			bottom: calc(56px + var(--space-3) + var(--over));
		}

		:global(:root:has(.menu-sheet:not([data-state='closed']))) .toaster {
			bottom: auto;
			top: calc(var(--window-chrome) + var(--space-2));
			z-index: calc(var(--z-menu) + 1);
		}

		.toast {
			max-inline-size: none;
		}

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
