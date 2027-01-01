<script lang="ts" module>
	/* WHY NOT BITS-UI: bits-ui's Button adds exactly one thing to the site element: it renders an <a> when given an href; everything that matters here is the real <button>'s already. */
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Button',
		category: 'primitive',
		role: 'every button: every tone, every size, icon-only or with words',
		basis: 'site:<button>',
		states: [
			'primary',
			'secondary',
			'ghost',
			'quiet',
			'danger',
			'small',
			'icon',
			'disabled',
			'pressed',
			'in use'
		]
	} satisfies DesignEntry;

	export type ButtonTone =
		| 'primary'
		| 'secondary'
		| 'ghost'
		| 'quiet'
		| 'danger'
		| 'danger-quiet'
		| 'danger-ghost'
		| 'link';

	export type ButtonSize = 'small' | 'medium';

	export type ButtonShape = 'box' | 'circle';
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	import Icon from '$lib/components/Icon.svelte';
	import Spinner from './Spinner.svelte';
	import { pressSize, pressSizeFor } from './press-size';
	import type { IconName } from '$lib/design/icons';
	import type { IconSize } from '$lib/components/Icon.svelte';

	interface Common extends HTMLButtonAttributes {
		tone?: ButtonTone;
		busy?: boolean;
		pressed?: boolean;
		inUse?: boolean;
		iconFilled?: boolean;
		full?: boolean;
		class?: string;
		shape?: ButtonShape;
		trailing?: IconName;
		iconSize?: IconSize;
	}

	interface Labelled extends Common {
		icon?: IconName;
		children: Snippet;
		shape?: never;
		tall?: never;
	}

	interface IconOnly extends Common {
		icon: IconName;
		'aria-label': string;
		children?: never;
		tall?: boolean;
	}

	type Props = Labelled | IconOnly;

	let {
		tone = 'secondary',
		shape = 'box',
		icon,
		iconSize = 18,
		full = false,
		busy = false,
		pressed,
		inUse = false,
		iconFilled = false,
		trailing,
		type = 'button',
		disabled,
		children,
		class: extra = '',
		tall = false,
		...rest
	}: Props = $props();

	const given = pressSize();
	const size = $derived(pressSizeFor(given));
</script>

<button
	{type}
	class="btn {tone} {size} {extra}"
	class:full
	class:circle={shape === 'circle'}
	class:icon-only={!children}
	class:tall
	class:in-use={inUse}
	disabled={disabled || busy}
	aria-busy={busy ? 'true' : undefined}
	aria-pressed={pressed === undefined ? undefined : pressed}
	{...rest}
>
	{#if busy}
		<Spinner size={16} />
	{:else if icon}
		<Icon name={icon} size={iconSize} filled={iconFilled || pressed === true} />
	{/if}
	{#if children}<span class="label">{@render children()}</span>{/if}
	{#if trailing}<span class="trailing"><Icon name={trailing} size={16} /></span>{/if}
</button>

<style>
	.btn.icon-only {
		padding: 0;
		aspect-ratio: 1;
	}

	.btn.icon-only.medium {
		inline-size: var(--control-height);
		block-size: var(--control-height);
	}

	.btn.icon-only.small {
		inline-size: var(--control-height-sm);
		block-size: var(--control-height-sm);
	}

	.btn.icon-only.tall {
		block-size: auto;
		align-self: stretch;
		aspect-ratio: auto;
	}

	.btn.circle {
		border-radius: var(--radius-full);
	}

	.btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		border: 1px solid transparent;
		border-radius: var(--radius-md);
		font: var(--text-body);
		line-height: 1;
		cursor: pointer;
		white-space: nowrap;
		inline-size: fit-content;
		transition:
			background var(--dur-instant) var(--ease),
			border-color var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease),
			scale var(--dur-instant) var(--ease);
		--btn-ground: transparent;
	}

	.btn:hover:not(:disabled, .quiet, .link) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--btn-ground));
	}

	.medium {
		padding: 0 var(--space-4);
		min-block-size: var(--control-height);
	}

	.small {
		padding: 0 var(--space-3);
		min-block-size: var(--control-height-sm);
		font: var(--text-body-sm);
	}

	.full {
		inline-size: 100%;
	}

	.primary {
		--btn-ground: var(--sift-accent);
		border-color: transparent;
		background-color: var(--btn-ground);
		color: var(--primary-foreground);
	}

	.secondary {
		--btn-ground: var(--sift-surface-2);
		border-color: var(--sift-line-strong);
		background-color: var(--btn-ground);
		color: var(--sift-ink);
	}

	.ghost {
		background-color: transparent;
		color: var(--sift-ink-2);
	}

	.quiet {
		padding: 0;
		min-block-size: 0;
		border: 0;
		background: none;
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.quiet:hover:not(:disabled) {
		background: none;
		color: var(--sift-ink);
		text-decoration: underline;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.btn {
			user-select: none;
		}

		:where(.btn.small, .quiet, .link) {
			position: relative;
		}

		.btn.small::after,
		.quiet::after,
		.link::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}

		:where(.quiet, .link) > .label {
			position: relative;
			z-index: 1;
		}
	}

	.link {
		display: inline;
		padding: 0;
		text-align: inherit;
		min-block-size: 0;
		inline-size: auto;
		border: 0;
		background: none;
		color: var(--sift-accent-text);
		font: inherit;
		line-height: inherit;
		white-space: normal;
		text-decoration: underline;
	}

	.link:hover:not(:disabled) {
		text-decoration-thickness: 2px;
	}

	.ghost[aria-pressed='true'] {
		--btn-ground: var(--sift-accent-bg);
		background-color: var(--btn-ground);
		color: var(--sift-accent-text);
	}

	.secondary[aria-pressed='true'] {
		--btn-ground: var(--sift-accent-bg);
		border-color: var(--sift-accent);
		background-color: var(--btn-ground);
		color: var(--sift-accent-text);
	}

	.ghost:hover:not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--btn-ground));
		color: var(--sift-ink);
	}

	.ghost.in-use:not(:disabled) {
		color: var(--sift-accent-text);
	}

	.ghost.in-use:hover:not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--btn-ground));
		color: var(--sift-accent-text);
	}

	.danger {
		border-color: var(--sift-bad);
		background-color: transparent;
		color: var(--sift-bad-text);
	}

	.danger-quiet {
		--btn-ground: var(--sift-surface-2);
		border-color: var(--sift-line-strong);
		background-color: var(--btn-ground);
		color: var(--sift-ink);
	}

	.danger-quiet:focus-visible:not(:disabled) {
		--btn-ground: var(--sift-bad-bg);
		border-color: var(--sift-bad);
		color: var(--sift-bad-text);
	}

	@media (hover: hover) {
		.danger-quiet:hover:not(:disabled) {
			--btn-ground: var(--sift-bad-bg);
			border-color: var(--sift-bad);
			color: var(--sift-bad-text);
		}
	}

	.danger-ghost {
		background-color: var(--btn-ground);
		color: var(--sift-ink-2);
	}

	.danger-ghost:focus-visible:not(:disabled) {
		--btn-ground: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	@media (hover: hover) {
		.danger-ghost:hover:not(:disabled) {
			--btn-ground: var(--sift-bad-bg);
			color: var(--sift-bad-text);
		}
	}

	.btn:disabled {
		opacity: var(--disabled-opacity);
		cursor: default;
	}

	.btn[aria-busy='true'] {
		opacity: 1;
		cursor: progress;
	}

	.btn:active:not(:disabled, .quiet, .link) {
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), var(--btn-ground));
		scale: var(--press-scale);
	}

	.label {
		display: inline-block;
	}

	.link > .label:not(:has(> :global(.icon))) {
		display: inline;
	}

	.label:has(> :global(.icon)) {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
	}

	.label:has(> :global(.icon:only-child)) {
		line-height: 0;
	}

	.trailing {
		display: inline-flex;
		margin-inline-start: calc(var(--space-2) * -0.5);
		opacity: 0.6;
	}
</style>
