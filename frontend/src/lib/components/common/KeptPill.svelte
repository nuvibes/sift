<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'KeptPill',
		category: 'primitive',
		role: 'a kept filter or layout drawn as a pill that previews what it holds',
		basis: 'own',
		states: ['default', 'applied', 'working']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no pill in the library, and there is nothing to build: this is the app's Pressable, RowMenu, ContextMenu and Tooltip, arranged; it owns the box. */

	import type { Snippet } from 'svelte';
	import type { IconName } from '$lib/design/icons';
	import Icon from '$lib/components/Icon.svelte';
	import ContextMenu from './ContextMenu.svelte';
	import RowMenu from './RowMenu.svelte';
	import Spinner from './Spinner.svelte';
	import Tooltip from './Tooltip.svelte';
	import VerbMenuItems from './VerbMenuItems.svelte';
	import Pressable from './Pressable.svelte';
	import type { Verb } from './verbs';
	import { stage } from '$lib/components/shell/stage.svelte';

	interface Props {
		id: string;
		name: string;
		onapply: () => void;
		holds?: Snippet;
		nothing?: string;
		wide?: boolean;
		verbs?: Verb[];
		icon?: IconName;
		applied?: boolean;
		busy?: boolean;
	}

	let {
		id,
		name,
		onapply,
		holds,
		nothing = '',
		verbs = [],
		wide = false,
		icon,
		applied = false,
		busy = false
	}: Props = $props();
</script>

<ContextMenu
	items={rightClick}
	label="More for {name}"
	triggerClass="kept-trigger"
	portalTo={stage.whatFillsTheWindow}
>
	<div class="kept" class:applied>
		<Tooltip label={holds ? '' : nothing} placement="top" {wide}>
			{#snippet detail()}
				{@render holds?.()}
			{/snippet}
			<Pressable
				class="name"
				feedback="wash"
				radius="sm"
				disabled={busy}
				aria-busy={busy ? 'true' : undefined}
				aria-current={applied ? 'true' : undefined}
				onclick={onapply}
			>
				{#if busy}
					<Spinner size={16} label="Saving {name}" />
				{:else if icon}
					<Icon name={icon} size={16} filled={applied} />
				{/if}
				{name}
			</Pressable>
		</Tooltip>
		{#if verbs.length > 0}
			<RowMenu {verbs} ids={[id]} label="More for {name}" portalTo={stage.whatFillsTheWindow} />
		{/if}
	</div>
</ContextMenu>

{#snippet rightClick()}
	<VerbMenuItems {verbs} ids={[id]} subjectId={id} />
{/snippet}

<style>
	:global(.kept-trigger) {
		display: inline-flex;
	}

	.kept {
		display: inline-flex;
		align-items: center;
		gap: var(--space-half);
		min-block-size: var(--control-height);
		padding-inline: var(--space-1);
		--kept-ink: var(--sift-ink);
		--kept-mark: var(--sift-ink-3);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
		transition: border-color var(--dur-instant) var(--ease);
	}

	.kept:hover {
		border-color: var(--sift-line-strong);
	}

	.kept.applied {
		--kept-ink: var(--sift-accent-text);
		--kept-mark: var(--sift-accent-text);
		border-color: var(--sift-accent);
		background: var(--sift-accent-bg);
	}

	.kept :global(.name) {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		padding: var(--space-1) var(--space-2);
		border-radius: var(--radius-sm);
		color: var(--kept-ink);
		font: var(--text-body-sm);
		white-space: nowrap;
	}

	.kept :global(.name .icon) {
		color: var(--kept-mark);
	}

	.kept.kept :global(button.more) {
		inline-size: var(--space-6);
		block-size: var(--space-6);
	}
</style>
