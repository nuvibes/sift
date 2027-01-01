<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { PILES_PER_PAGE, cropUrl, faceGroups, type FaceGroup } from '$lib/people/faces.svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';

	const near = new SvelteSet<string>();

	interface Props {
		open?: boolean;
		count: number;
		fromPileId: string;
		onmove: (pileId: string | null) => void;
	}

	let { open = $bindable(false), count, fromPileId, onmove }: Props = $props();

	let groups = $state<FaceGroup[]>([]);
	let loading = $state(false);
	let chosen = $state<string | null | undefined>(undefined);

	$effect(() => {
		if (!open) return;
		chosen = undefined;
		loading = true;
		void faceGroups('open', { limit: PILES_PER_PAGE, offset: 0 }).then((answer) => {
			groups = answer.groups.filter((group) => group.id !== fromPileId);
			loading = false;
		});
	});

	const noun = $derived(count === 1 ? '1 face' : `${counted(count)} faces`);
</script>

<ConfirmDialog
	bind:open
	title={`Where should ${noun} go?`}
	consequence="Move faces that Sift added to the wrong group. Sift doesn't change them again, even if it scans the files again."
	confirmLabel={`Move ${noun}`}
	destructive={false}
	onconfirm={() => chosen !== undefined && onmove(chosen)}
>
	{#snippet extra()}
		<div class="choices">
			<Pressable
				class="choice new"
				feedback="none"
				radius="md"
				picked={chosen === null}
				onclick={() => (chosen = null)}
			>
				<span class="label">A new group</span>
				<span class="quiet small">Moves these faces out of their current group.</span>
			</Pressable>

			{#if loading}
				<Skeleton lines={3} />
			{:else if groups.length === 0}
				<Empty scope="block">
					There aren't any other groups, so you can only move these faces to a new one.
				</Empty>
			{:else}
				<Scroller>
					<ul>
						{#each groups as group (group.id)}
							<li>
								<Pressable
									class="choice"
									feedback="none"
									radius="md"
									picked={chosen === group.id}
									onclick={() => (chosen = group.id)}
								>
									<span class="faces">
										{#each group.faces.slice(0, 4) as face (face.track_id)}
											<img
												{@attach picture(() =>
													near.has(face.track_id) ? cropUrl(face) : undefined
												)}
												alt=""
												decoding="async"
												{@attach whenNear(() => near.add(face.track_id))}
											/>
										{/each}
									</span>
									<span class="quiet small">
										{group.size === 1 ? '1 face' : `${counted(group.size)} faces`}
									</span>
								</Pressable>
							</li>
						{/each}
					</ul>
				</Scroller>
				<p class="quiet small">
					The largest groups come first, and only the first {PILES_PER_PAGE} are listed.
				</p>
			{/if}
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.choices {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		max-inline-size: 46ch;
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.choices :global(.choice) {
		inline-size: 100%;
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-2);
		border: 1px solid var(--sift-line-strong);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		font: var(--text-label);
		text-align: start;
	}

	.choices :global(.choice.new) {
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-1);
	}

	.faces {
		display: flex;
		gap: var(--space-1);
	}

	.faces img {
		inline-size: var(--space-10);
		block-size: var(--space-10);
		border-radius: var(--radius-sm);
		object-fit: cover;
		background: var(--sift-surface-2);
	}

	.small {
		font: var(--text-body-sm);
	}

	.label {
		font: var(--text-label);
	}
	.choices :global(.scroll-root) {
		max-block-size: 40vh;
	}
</style>
