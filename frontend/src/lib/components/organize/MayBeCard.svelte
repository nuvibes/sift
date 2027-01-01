<script lang="ts">
	import { goto } from '$app/navigation';

	import FaceCovers from '$lib/components/faces/FaceCovers.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { CROPS_ON_A_CARD, type MayBeGroup, type ToCheckItem } from '$lib/people/faces.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		card: ToCheckItem;
		busy: boolean;
		answering: boolean;
		onyes: (pileIds: string[], trackIds: string[]) => void;
		onno: (pileIds: string[]) => void;
	}

	let { card, busy, answering, onyes, onno }: Props = $props();

	let changed = $state<Record<string, boolean>>({});

	const name = $derived(card.person_name ?? '');

	function chosen(group: MayBeGroup): boolean {
		return changed[group.pile_id] ?? group.ticked;
	}

	function toggle(group: MayBeGroup): void {
		changed[group.pile_id] = !chosen(group);
	}

	const GROUPS_ON_A_CARD = 3;

	const shown = $derived(card.groups.slice(0, GROUPS_ON_A_CARD));
	const unseen = $derived(card.groups.length - shown.length);

	const across = $derived(shown.length === 3 ? 2 : shown.length === 2 ? 3 : 6);
	const cells = $derived(CROPS_ON_A_CARD / Math.max(1, shown.length));

	function drawn(group: MayBeGroup) {
		return group.faces.slice(
			0,
			Math.max(group.size, group.faces.length) > cells ? cells - 1 : cells
		);
	}

	const ticked = $derived(shown.filter((group) => chosen(group)));

	const asking = $derived(
		shown.length === 1
			? `This group could be ${name}`
			: `These ${shown.length.toLocaleString()} groups could be ${name}`
	);

	const herInput = $derived(
		`/organize/known-people/${encodeURIComponent(card.id)}?show=suggested&via=faces`
	);

	const guide = $derived(
		shown.length === 1
			? `Deselect the group if it isn't ${name}.`
			: `The best matches are first. Deselect any that aren't ${name}.`
	);

	function faces(count: number): string {
		return count === 1 ? '1 face' : `${count.toLocaleString()} faces`;
	}

	function likeness(group: MayBeGroup): string | null {
		if (group.likeness === null || group.likeness === undefined) return null;
		const measured = group.reasons.some(
			(reason) => reason.kind === 'likeness' || reason.kind === 'stash-box'
		);
		if (!measured) return null;
		return `${Math.round(group.likeness * 100)}%`;
	}

	const reasons = $derived.by(() => {
		const folders = new Set<string>();
		const boxes = new Set<string>();
		let starters = false;
		for (const group of shown) {
			for (const reason of group.reasons) {
				if (reason.kind === 'folder' && reason.folder_name) folders.add(reason.folder_name);
				if (reason.kind === 'stash-box') {
					starters = true;
					for (const box of reason.box_names ?? []) boxes.add(box);
				}
			}
		}
		const said = [...folders].map(
			(folder) => `Some of these files are in the folder ${folder}, which Sift added to ${name}.`
		);
		if (starters) {
			const named = [...boxes].sort();
			const last = named.pop() ?? 'a stash-box';
			const before = named.length ? `${named.map((box) => `${box}'s`).join(', ')} and ` : '';
			said.push(
				`Sift compared these groups to ${before}${last}'s pictures of ${name}, because you haven't confirmed any of their faces yet.`
			);
		}
		return said;
	});

	const told = $derived([guide, ...reasons].join(' '));

	function inFolder(group: MayBeGroup): string | null {
		const reason = group.reasons.find((one) => one.kind === 'folder' && one.folder_name);
		if (!reason) return null;
		return `${counted(reason.in_folder ?? 0)} of its ${counted(reason.group_files ?? 0)} files are in ${reason.folder_name}`;
	}

	function tickSays(group: MayBeGroup): string {
		const share = likeness(group);
		return [`${faces(group.size)}${share ? ` \u00b7 ${share}` : ''}`, inFolder(group)]
			.filter(Boolean)
			.join('. ');
	}

	function reviewHref(group: MayBeGroup): string {
		return `/organize/may-be/${encodeURIComponent(card.id)}/${encodeURIComponent(group.pile_id)}`;
	}

	function yes(): void {
		onyes(
			ticked.map((group) => group.pile_id),
			ticked.flatMap((group) => drawn(group).map((face) => face.track_id))
		);
	}
</script>

<DecisionCard opens={herInput} linked={unseen === 0} detailLines={2}>
	<div class="strips" class:pair={shown.length === 2} class:three={shown.length === 3}>
		{#each shown as group (group.pile_id)}
			<FaceCovers
				faces={drawn(group)}
				total={group.size}
				most={cells}
				{across}
				href={reviewHref(group)}
				label={`Review the ${faces(group.size)} that could be ${name} one at a time`}
			/>
		{/each}
	</div>
	<div class="ticks" class:pair={shown.length === 2} class:three={shown.length === 3}>
		{#each shown as group (group.pile_id)}
			<Tooltip label={tickSays(group)} stretch shrinks>
				<Pressable
					class="tick"
					feedback="wash"
					radius="md"
					aria-pressed={chosen(group)}
					disabled={momentary(busy)}
					onclick={() => toggle(group)}
				>
					<Checkbox state={chosen(group) ? 'on' : 'off'} mark />
					<span class="count">
						{faces(group.size)}{#if likeness(group)}<span class="sure">
								&nbsp;&middot; {likeness(group)}
							</span>{/if}
					</span>
				</Pressable>
			</Tooltip>
		{/each}
	</div>

	{#snippet question()}{asking}{/snippet}
	{#snippet detail()}<Tooltip label={told}><span class="told">{told}</span></Tooltip>{/snippet}
	{#snippet answers()}
		<div class="answer-line">
			<Answers
				yes={{
					label: 'Yes',
					icon: 'check',
					run: yes,
					disabled: ticked.length === 0,
					why: GREYED.nothingSelected
				}}
				rest={[
					{
						label: 'No',
						icon: 'close',
						run: () => onno(shown.map((group) => group.pile_id))
					},
					{
						label: 'Review each face',
						icon: 'arrow_forward',
						run: () => void goto(reviewHref(card.groups[0]))
					}
				]}
				about={name}
				busy={answering}
				disabled={momentary(busy)}
			/>
			{#if unseen > 0}
				<a class="others" href={herInput}>and {unseen.toLocaleString()} more</a>
			{/if}
		</div>
	{/snippet}
</DecisionCard>

<style>
	.strips,
	.ticks {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-1);
	}

	.strips.pair,
	.ticks.pair {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}

	.strips.three,
	.ticks.three {
		grid-template-columns: repeat(3, minmax(0, 1fr));
	}

	.ticks {
		min-block-size: var(--control-height);
	}

	.ticks :global(.tick) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		padding: var(--space-1);
		text-align: start;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.count {
		min-inline-size: 0;
	}

	.sure {
		color: var(--sift-ink);
	}

	.told {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		overflow: hidden;
	}

	.answer-line {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.others {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
