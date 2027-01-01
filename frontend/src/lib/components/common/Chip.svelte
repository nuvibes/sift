<script lang="ts" module>
	/* WHY NOT BITS-UI: bits-ui has no chip. */
	import type { DesignEntry } from '$lib/design/entry';
	import type { ChoicePicture } from './verbs';
	import type { IconName as GlyphName } from '$lib/design/icons';

	export const design = {
		name: 'Chip',
		category: 'primitive',
		role: 'a small labeled pill or square: a filter token, a tag, a count, a mark',
		basis: 'own',
		states: [
			'neutral',
			'quiet',
			'outline',
			'accent',
			'selected',
			'disabled',
			'removable',
			'the cross at rest',
			'the cross on hover',
			'picture',
			'sm',
			'md',
			'lg'
		]
	} satisfies DesignEntry;

	export type ChipSize = 'sm' | 'md' | 'lg';

	export type ChipShape = 'pill' | 'square';

	export type ChipTone = 'neutral' | 'quiet' | 'outline' | 'accent' | 'state';

	export interface ChipPicture extends Omit<ChoicePicture, 'src'> {
		src: string | null;
		name: string;
		glyph?: GlyphName;
	}
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Avatar from './Avatar.svelte';
	import Checkbox from './Checkbox.svelte';
	import ConfirmDialog from './ConfirmDialog.svelte';
	import Pressable from './Pressable.svelte';
	import {
		chipRemoveSkipped,
		recallInterfaceState,
		skipChipRemoveConfirm
	} from '$lib/shell/interface-state.svelte';
	import { shortName } from '$lib/entity/short-name';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		size?: ChipSize;
		shape?: ChipShape;
		tone?: ChipTone;
		selected?: boolean;
		refused?: boolean;
		icon?: IconName;
		picture?: ChipPicture;
		lead?: Snippet;
		trail?: Snippet;
		aside?: Snippet;
		onselect?: () => void;
		trigger?: Record<string, unknown>;
		href?: string;
		inert?: boolean;
		onremove?: () => void;
		removeLabel?: string;
		confirm?: { what: string; file?: string | null; where?: string; also?: string };
		dropping?: boolean;
		disabled?: boolean;
		class?: string;
		label?: string;
		children: Snippet;
	}

	let {
		size = 'md',
		shape = 'pill',
		tone = 'neutral',
		selected = false,
		refused = false,
		icon,
		picture,
		lead,
		trail,
		aside,
		onselect,
		trigger,
		href,
		inert = false,
		onremove,
		removeLabel = 'Remove',
		confirm,
		dropping = false,
		disabled = false,
		class: extra = '',
		label,
		children
	}: Props = $props();

	$effect(() => {
		if (href !== undefined && onselect !== undefined) {
			throw new Error('A chip goes somewhere or does something, not both. See `href`.');
		}
		if (trigger !== undefined && (onselect !== undefined || href !== undefined)) {
			throw new Error('A chip that opens a menu does only that. See `trigger`.');
		}
	});

	const ICON = 16;

	function press(event: MouseEvent) {
		event.stopPropagation();
		onselect?.();
	}

	let asking = $state(false);
	let stopAsking = $state(false);

	$effect(() => {
		if (confirm) void recallInterfaceState();
	});

	export function askToRemove(): void {
		if (confirm && (confirm.also || !chipRemoveSkipped())) {
			stopAsking = false;
			asking = true;
			return;
		}
		onremove?.();
	}

	function crossed(event: MouseEvent) {
		event.stopPropagation();
		askToRemove();
	}

	function confirmed() {
		if (stopAsking) skipChipRemoveConfirm();
		onremove?.();
	}
</script>

{#snippet inside()}
	{#if picture}
		<span class="shot">
			<Avatar
				src={picture.src}
				instead={picture.instead}
				name={picture.name}
				shape="face"
				mark={picture.mark ?? false}
				glyph={picture.glyph}
			/>
		</span>
	{/if}
	{#if icon}<Icon name={icon} size={ICON} />{/if}
	{@render lead?.()}
	<span class="label">{@render children()}</span>
	{@render trail?.()}
{/snippet}

<span
	class="chip {size} {shape} {tone} {extra}"
	class:selected
	class:refused
	class:dropping
	class:disabled
	class:inert
	class:pressable={Boolean(onselect) || Boolean(href) || Boolean(trigger)}
>
	{#if trigger}
		<button type="button" class="body" {disabled} aria-label={label} {...trigger}>
			{@render inside()}
		</button>
	{:else if onselect}
		<button type="button" class="body" onclick={press} {disabled} aria-label={label}>
			{@render inside()}
		</button>
	{:else if href}
		<a
			class="body"
			{href}
			aria-label={label}
			aria-current={selected ? 'page' : undefined}
			aria-disabled={inert ? 'true' : undefined}
		>
			{@render inside()}
		</a>
	{:else}
		<span class="body" aria-label={label} role={label ? 'img' : undefined}>
			{@render inside()}
		</span>
	{/if}

	{#if aside}
		<span class="aside">{@render aside()}</span>
	{/if}

	{#if onremove}
		<button type="button" class="remove" onclick={crossed} aria-label={removeLabel} {disabled}>
			<Icon name="close" size={ICON} />
		</button>
	{/if}
</span>

{#if confirm}
	<ConfirmDialog
		bind:open={asking}
		title="Remove {confirm.what} from {confirm.file ? shortName(confirm.file) : 'this file'}?"
		consequence="This doesn't delete or move the file."
		consequenceClass={confirm.also || confirm.where ? 'about-it' : undefined}
		confirmLabel="Remove"
		onconfirm={confirmed}
	>
		{#snippet extra()}
			{#if confirm?.also}<p class="also">{confirm.also}</p>{/if}
			{#if confirm?.where}
				<div class="subject">
					<span class="chip {size} {shape} {tone} pressable">
						<a class="body" href={confirm.where} onclick={() => (asking = false)}>
							{@render inside()}
						</a>
					</span>
				</div>
			{/if}
		{/snippet}
		{#snippet below()}
			{#if !confirm?.also}
				<div class="again">
					<Pressable
						class="tick"
						feedback="wash"
						radius="md"
						aria-pressed={stopAsking}
						onclick={() => (stopAsking = !stopAsking)}
					>
						<Checkbox state={stopAsking ? 'on' : 'off'} mark />
						<span>Don't ask again before removing</span>
					</Pressable>
				</div>
			{/if}
		{/snippet}
	</ConfirmDialog>
{/if}

<style>
	.chip {
		display: inline-flex;
		align-items: center;
		max-inline-size: 100%;
		vertical-align: middle;
		font: var(--text-label);
		line-height: 1;
		border: 1px solid transparent;
		--chip-ground: transparent;
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease),
			box-shadow var(--dur-fast) var(--ease);
	}

	.chip.sm {
		block-size: var(--chip-height-sm);
	}
	.chip.md {
		block-size: var(--chip-height);
	}
	.chip.lg {
		block-size: var(--chip-height-lg);
	}

	.sm .body,
	.md .body {
		padding-inline: var(--chip-pad);
	}
	.lg .body {
		padding-inline: var(--chip-pad-lg);
	}

	.chip.pill {
		border-radius: var(--radius-full);
	}
	.chip.square {
		border-radius: var(--radius-sm);
	}

	.chip.neutral {
		--chip-ground: var(--sift-surface-4);
		background-color: var(--chip-ground);
		color: var(--sift-ink-2);
	}

	.chip.quiet {
		border-color: var(--sift-line);
		background-color: transparent;
		color: var(--sift-ink-2);
	}

	.chip.outline {
		border-color: var(--sift-line);
		border-style: dashed;
		background-color: transparent;
		color: var(--sift-ink-2);
	}

	.chip.state {
		--chip-ground: var(--state-bg);
		background-color: var(--chip-ground);
		color: var(--state-ink);
	}

	.chip.state.selected {
		--chip-ground: var(--state-bg);
		background-color: var(--chip-ground);
		color: var(--state-ink);
		box-shadow: inset 0 0 0 var(--hairline) currentcolor;
	}

	.chip.accent,
	.chip.selected {
		--chip-ground: var(--sift-accent-bg);
		background-color: var(--chip-ground);
		color: var(--sift-accent-text);
	}

	.chip.refused {
		--chip-ground: var(--sift-bad-bg);
		background-color: var(--chip-ground);
		color: var(--sift-bad-text);
	}

	.chip.pressable:not(.disabled):has(.body:hover) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--chip-ground));
		color: var(--hover-ink);
	}

	.chip.pressable:not(.disabled):has(.body:active) {
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), var(--chip-ground));
		color: var(--hover-ink);
	}

	.chip.dropping {
		box-shadow: var(--focus-ring);
		background-color: color-mix(in srgb, currentColor var(--layer-dragged), var(--chip-ground));
		color: var(--sift-accent-text);
	}

	.chip.disabled {
		opacity: var(--disabled-opacity);
	}

	.chip.inert {
		opacity: 0.6;
		pointer-events: none;
	}

	.body {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
		block-size: 100%;
		border: 0;
		background: transparent;
		color: inherit;
		font: inherit;
		cursor: inherit;
		white-space: nowrap;
	}

	.body > :global(*) {
		flex: none;
	}

	.body > .label {
		flex: 0 1 auto;
		min-inline-size: 0;
	}

	button.body:not(:disabled) {
		cursor: pointer;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		button.body,
		a.body,
		.remove {
			position: relative;
		}

		button.body::after,
		a.body::after,
		.remove::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}

		.chip.pressable.sm,
		.chip.sm:has(> .remove) {
			margin-block: calc((var(--touch-target) - var(--chip-height-sm)) / 2);
		}

		.chip.pressable.md,
		.chip.md:has(> .remove) {
			margin-block: calc((var(--touch-target) - var(--chip-height)) / 2);
		}

		.chip.pressable.lg,
		.chip.lg:has(> .remove) {
			margin-block: calc((var(--touch-target) - var(--chip-height-lg)) / 2);
		}
	}

	a.body {
		color: inherit;
		text-decoration: none;
		cursor: pointer;
	}

	.shot {
		display: block;
		flex: none;
		block-size: 100%;
		aspect-ratio: 1;
		border-radius: var(--radius-full);
		overflow: hidden;
		margin-inline-start: calc(var(--chip-pad) * -1);
	}

	.lg .shot {
		margin-inline-start: calc(var(--chip-pad-lg) * -1);
	}

	.label {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		line-height: normal;
	}

	.aside {
		display: inline-flex;
		align-items: center;
		margin-inline-start: calc(var(--chip-pad) * -1 + var(--space-1));
		padding-inline-end: var(--chip-pad);
	}

	.remove {
		display: grid;
		place-items: center;
		block-size: 100%;
		border: 0;
		border-start-end-radius: inherit;
		border-end-end-radius: inherit;
		background: transparent;
		color: inherit;
		cursor: pointer;
		transition:
			transform var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease),
			opacity var(--dur-fast) var(--ease),
			translate var(--dur-fast) var(--ease);
	}

	.remove {
		opacity: 0;
		translate: 0 100%;
		pointer-events: none;
		inline-size: 0;
		padding-inline: 0;
		margin-inline-start: 0;
		overflow: hidden;
	}

	.chip:hover .remove,
	.chip:focus-within .remove {
		opacity: 1;
		translate: none;
		pointer-events: auto;
		inline-size: auto;
		padding-inline: var(--space-1) var(--chip-pad);
		margin-inline-start: calc(var(--chip-pad) * -1);
		overflow: visible;
	}

	.chip:hover .aside + .remove,
	.chip:focus-within .aside + .remove {
		margin-inline-start: 0;
	}

	@media (hover: none) {
		.remove {
			opacity: 1;
			translate: none;
			pointer-events: auto;
			inline-size: auto;
			padding-inline: var(--space-1) var(--chip-pad);
			margin-inline-start: calc(var(--chip-pad) * -1);
			overflow: visible;
		}

		.aside + .remove {
			margin-inline-start: 0;
		}
	}

	.remove:not(:disabled):hover {
		transform: scale(1.18);
		color: var(--sift-ink);
	}

	.body:focus-visible,
	.remove:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
		border-radius: inherit;
	}

	:global(:root[data-motion='reduce']) .chip {
		transition: none;
	}

	:global(.consequence.about-it.about-it) {
		margin-block-end: var(--space-3);
	}

	.also {
		margin: 0;
		margin-block-end: var(--space-3);
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.subject {
		display: flex;
		margin-block-end: var(--space-5);
	}

	.again {
		margin: var(--space-3) 0 var(--space-5);
	}

	.again :global(.tick) {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		padding: var(--space-2) var(--space-3);
		text-align: start;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	:global(:root[data-motion='reduce']) .remove {
		transition: none;
		translate: none;
	}
</style>
