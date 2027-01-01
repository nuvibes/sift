<script lang="ts">
	/* NOT ON THE GALLERY: a piece of `AssetView`, exempt as the dynamic host. */
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import EntityPreview, { entityPicture } from '$lib/components/EntityPreview.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import EntityRow from '$lib/components/common/EntityRow.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import { pageOf } from '$lib/entity/related.svelte';
	import { filingLabel, filingName, filingRemovalLabel, type Filing } from '$lib/library/filings';
	import { session } from '$lib/shell/session.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { clearsNames } from '$lib/people/off-files';
	import { nameOrigin } from '$lib/people/origin';
	import type { FileBand, Membership } from './file-band.svelte';

	interface Props {
		band: FileBand;
		fileId: string;
		name?: string | null;
	}

	let { band, fileId, name = null }: Props = $props();

	const THE = { collection: 'the Collection', photo_set: 'the Photo Set', song: 'the Song' };

	const chips: Record<string, Chip | undefined> = $state({});
</script>

<Fold section summary="Enrichment" remember="sift.file.fold.enrichment" weight={450}>
	<div class="entities">
		{#if band.bandFor === fileId && band.people.length + band.filings.length + band.partOf.length + band.tags.length === 0}
			<Empty scope="block">
				This file doesn't have any People, Sites, Collections, Photo Sets, Tags or Songs yet.
			</Empty>
		{/if}
		{#if band.people.length > 0}
			<EntityRow icon="person" label="People">
				{#each band.people as person (person.id)}
					{@const origin = nameOrigin(person)}
					<div class="slot">
						<ContextMenu label="{person.name} on this file" triggerClass="trigger">
							{#snippet items()}
								{#if session.isAdmin}
									<ContextMenuItem
										label="Remove person"
										icon="close"
										onselect={() => chips[person.id]?.askToRemove()}
									/>
								{/if}
							{/snippet}
							<EntityPreview
								kind="person"
								id={person.id}
								name={person.name}
								cover={person}
								onThisFile={origin}
							>
								{#snippet children({ props })}
									<span {...props} class="hovered">
										<Chip
											bind:this={chips[person.id]}
											tone="quiet"
											href={pageOf('person', person.id)}
											picture={entityPicture('person', person.id, person.name, person)}
											onremove={session.isAdmin ? () => void band.detach(person) : undefined}
											removeLabel="Remove {person.name} from this file"
											confirm={{
												what: person.name,
												file: name,
												where: pageOf('person', person.id),
												also: person.named_faces
													? clearsNames(person.named_faces, person.name)
													: undefined
											}}
											label={origin ? `${person.name}, ${origin.label}` : undefined}
										>
											{person.name}
											{#snippet trail()}
												{#if origin}<span class="origin">
														<Icon name={origin.icon} size={14} />
													</span>{/if}
											{/snippet}
										</Chip>
									</span>
								{/snippet}
							</EntityPreview>
						</ContextMenu>
					</div>
				{/each}
			</EntityRow>
		{/if}

		{#if band.filings.length > 0}
			{#snippet siteChip(filing: Filing, props: Record<string, unknown>)}
				<span {...props} class="hovered">
					<Chip
						tone="quiet"
						href={filing.site_id ? pageOf('site', filing.site_id) : undefined}
						picture={filing.site_id && filing.site
							? entityPicture('site', filing.site_id, filing.site, filing)
							: undefined}
						onremove={session.isAdmin ? () => void band.unfile(filing.username_id) : undefined}
						removeLabel={filingRemovalLabel(filing)}
						confirm={{
							what: filingLabel(filing),
							file: name,
							where: filing.site_id ? pageOf('site', filing.site_id) : undefined
						}}
					>
						{filingName(filing)}
					</Chip>
				</span>
			{/snippet}
			<EntityRow icon="public" label="Sites">
				{#each band.filings as filing (filing.username_id)}
					{#if filing.site_id && filing.site}
						<EntityPreview kind="site" id={filing.site_id} name={filing.site} cover={filing}>
							{#snippet children({ props })}
								{@render siteChip(filing, props)}
							{/snippet}
						</EntityPreview>
					{:else}
						{@render siteChip(filing, {})}
					{/if}
				{/each}
			</EntityRow>
		{/if}

		{#snippet memberChip(one: Membership)}
			<EntityPreview kind={one.kind} id={one.id} name={one.name} cover={one}>
				{#snippet children({ props })}
					<span {...props} class="hovered">
						<Chip
							tone="quiet"
							href={pageOf(one.kind, one.id)}
							picture={entityPicture(one.kind, one.id, one.name, one)}
							onremove={session.isAdmin ? () => void band.leave(one) : undefined}
							removeLabel={one.kind === 'collection'
								? `Remove from the Collection ${one.name}`
								: one.kind === 'song'
									? `Remove the Song ${one.name}`
									: `Remove from the Photo Set ${one.name}`}
							confirm={{
								what: `${THE[one.kind]} ${one.name}`,
								file: name,
								where: pageOf(one.kind, one.id)
							}}
						>
							{one.name}
						</Chip>
					</span>
				{/snippet}
			</EntityPreview>
		{/snippet}

		{#if band.heldBy.length > 0}
			<EntityRow icon="box" label="Collections">
				{#each band.heldBy as one (one.id)}
					{@render memberChip(one)}
				{/each}
			</EntityRow>
		{/if}

		{#if band.shotIn.length > 0}
			<EntityRow icon="photo_library" label="Photo Sets">
				{#each band.shotIn as one (one.id)}
					{@render memberChip(one)}
				{/each}
			</EntityRow>
		{/if}

		{#if band.tags.length > 0}
			<EntityRow icon="shoppingmode" label="Tags">
				{#each band.tags as tag (tag.id)}
					<EntityPreview kind="tag" id={tag.id} name={tag.name}>
						{#snippet children({ props })}
							<span {...props} class="hovered">
								<Chip
									tone="quiet"
									href={pageOf('tag', tag.id)}
									picture={entityPicture('tag', tag.id, tag.name)}
									onremove={session.isAdmin ? () => void band.untag(tag.id) : undefined}
									removeLabel="Remove {tag.name} from this file"
									confirm={{
										what: `the Tag ${tag.name}`,
										file: name,
										where: pageOf('tag', tag.id)
									}}
								>
									{tag.name}
								</Chip>
							</span>
						{/snippet}
					</EntityPreview>
				{/each}
			</EntityRow>
		{/if}

		{#if band.setTo.length > 0}
			<EntityRow icon="music_note_2" label="Song">
				{#each band.setTo as one (one.id)}
					{@render memberChip(one)}
				{/each}
			</EntityRow>
		{/if}
	</div>
</Fold>

<style>
	.origin {
		display: inline-flex;
		color: var(--sift-ink-3);
	}

	.entities {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.slot :global(.trigger) {
		display: block;
	}

	.hovered {
		display: flex;
		max-inline-size: 16ch;
	}
</style>
