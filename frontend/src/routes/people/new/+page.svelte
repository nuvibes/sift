<script lang="ts">
	import { goto } from '$app/navigation';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import NewEntity from '$lib/components/entity/NewEntity.svelte';
	import { recordFrom } from '$lib/components/entity/record-draft';
	import { people } from '$lib/people/people.svelte';
	import { entityTags } from '$lib/entity/entity-tags.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import Empty from '$lib/components/common/Empty.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';

	const crumbs = [{ label: 'People', href: '/people' }, { label: 'New person' }];

	const here = stillHere();

	async function create(draft: Record<string, unknown>, cover: File | null): Promise<void> {
		const name = String(draft.name);
		const details = String(draft.details ?? '').trim();
		const made = await people.create(name, false, {
			notes: details || null,
			record: recordFrom('person', draft),
			aliases: ((draft.aliases as string[]) ?? []).filter(Boolean),
			links: ((draft.links as string[]) ?? []).filter(Boolean)
		});
		try {
			for (const tag of (draft.tags as { id: string }[] | undefined) ?? []) {
				await entityTags.set('people', made.id, tag.id, true);
			}
			if (cover) await people.uploadCover(made.id, cover);
			toasts.show([thing('person', made.id, name), ' was added'], { tone: 'success' });
			const claimed = made.faces_claimed ?? 0;
			if (claimed > 0) {
				toasts.show(
					[
						`Sift already had ${counted(claimed)} ${claimed === 1 ? 'photo' : 'photos'} of `,
						thing('person', made.id, name),
						' from a file or folder you imported, so it can now recognize them'
					],
					{ tone: 'info' }
				);
			}
		} catch (error) {
			toasts.show(
				[thing('person', made.id, name), " was added, but some details couldn't be saved"],
				{
					tone: 'error',
					partFailure: error
				}
			);
		}
		if (here()) await goto(`/people/${made.id}`);
	}
</script>

{#if session.isAdmin}
	<NewEntity
		subject="person"
		noun="Person"
		{crumbs}
		oncreate={create}
		oncancel={() => void leaveFor('/people')}
	/>
{:else}
	<PageFrame {crumbs}>
		<Empty scope="page" icon="lock" title="Only admins can add people">
			Ask your admin to add the Person for you.
		</Empty>
	</PageFrame>
{/if}
