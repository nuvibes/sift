<script lang="ts" module>
	import type { IconName } from '$lib/design/icons';

	export interface Destination {
		id: string;
		href: string;
		label: string;
		icon: IconName;
		count?: number;
		unit?: string;
		open?: (event: MouseEvent) => void;
		act?: { icon: IconName; name: string; label: string; pressed: boolean; press: () => void };
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it is the list the phone's Library and More screens are made of, and both are screens of their own at a real address; the rows it is built from (`DataRows`, `DataRow`) are drawn on the gallery in every state they have. */

	import Button from '$lib/components/common/Button.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		items: readonly Destination[];
		label: string;
	}

	let { items, label }: Props = $props();
</script>

<div class="places">
	<DataRows {items} key={(item) => item.id} {label}>
		{#snippet row(item)}
			{@const act = item.act}
			{#snippet end()}
				{#if act}
					<span class="act">
						<Tooltip label={act.label}>
							<Button
								tone="ghost"
								icon={act.icon}
								aria-label={act.name}
								aria-pressed={act.pressed}
								onclick={act.press}
							/>
						</Tooltip>
					</span>
					<span class="onward"><Icon name="chevron_right" size={20} /></span>
				{/if}
			{/snippet}
			<DataRow trailing={act ? end : undefined}>
				<a class="go" href={item.href} onclick={item.open}>
					<Icon name={item.icon} size={20} />
					<span class="name">{item.label}</span>
					{#if item.count !== undefined}
						<span class="count">{counted(item.count)}{item.unit ? ` ${item.unit}` : ''}</span>
					{/if}
					{#if !act}
						<span class="onward"><Icon name="chevron_right" size={20} /></span>
					{/if}
				</a>
			</DataRow>
		{/snippet}
	</DataRows>
</div>

<style>
	.places :global(.line) {
		position: relative;
	}

	.go {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
		color: var(--sift-ink);
		text-decoration: none;
		font: var(--text-body);
	}

	.go::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius-sm);
	}

	.go:focus-visible {
		outline: none;
	}

	.go:focus-visible::after {
		box-shadow: var(--focus-ring);
	}

	.act {
		position: relative;
		z-index: 1;
		display: inline-flex;
	}

	.name {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.count {
		flex: none;
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.onward {
		display: inline-flex;
		color: var(--sift-ink-3);
	}
</style>
