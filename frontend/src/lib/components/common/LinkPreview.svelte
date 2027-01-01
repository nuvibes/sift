<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'LinkPreview',
		category: 'composition',
		role: 'a card about the thing under the pointer, shown while a link is hovered',
		basis: 'bits-ui:LinkPreview',
		states: ['closed', 'open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { LinkPreview } from 'bits-ui';
	import { surface } from '$lib/shell/motion.svelte';

	interface Props {
		trigger: Snippet<[{ props: Record<string, unknown> }]>;
		card: Snippet;
		openDelay?: number;
		closeDelay?: number;
		side?: 'top' | 'bottom' | 'left' | 'right';
		onOpenChange?: (open: boolean) => void;
	}

	let {
		trigger,
		card,
		openDelay = 350,
		closeDelay = 300,
		side = 'top',
		onOpenChange
	}: Props = $props();

	let open = $state(false);

	let door = $state<Element | undefined>(undefined);

	function described(props: Record<string, unknown>): Record<string, unknown> {
		return {
			...props,
			role: undefined,
			'aria-haspopup': undefined,
			'aria-expanded': undefined
		};
	}

	function changed(next: boolean): void {
		if (next && typeof document !== 'undefined') door = document.fullscreenElement ?? undefined;
		open = next;
		onOpenChange?.(next);
	}
</script>

<LinkPreview.Root {open} onOpenChange={changed} {openDelay} {closeDelay}>
	<LinkPreview.Trigger>
		{#snippet child({ props })}
			{@render trigger({ props: described(props) })}
		{/snippet}
	</LinkPreview.Trigger>

	<LinkPreview.Portal to={door}>
		<LinkPreview.Content {side} sideOffset={8} forceMount>
			{#snippet child({ props, wrapperProps, open: shown })}
				{#if shown}
					<div {...wrapperProps}>
						<div {...props} class="preview" transition:surface>
							{@render card()}
						</div>
					</div>
				{/if}
			{/snippet}
		</LinkPreview.Content>
	</LinkPreview.Portal>
</LinkPreview.Root>

<style>
	.preview {
		z-index: var(--z-tip);
		max-inline-size: 44ch;
		padding: var(--space-3);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-3);
		color: var(--sift-ink);
	}
</style>
