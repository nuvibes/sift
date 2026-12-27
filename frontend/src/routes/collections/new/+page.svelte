<script lang="ts">
	/* A collection that does not exist yet. A guest's is their own; its picture is an admin's to
	   set, so a guest is not offered one. */
	import { goto } from '$app/navigation';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import NewEntity from '$lib/components/entity/NewEntity.svelte';
	import { collections } from '$lib/library/collections.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';

	const crumbs = [{ label: 'Collections', href: '/collections' }, { label: 'New Collection' }];

	const here = stillHere();

	async function create(draft: Record<string, unknown>, cover: File | null): Promise<void> {
		const name = String(draft.name);
		const made = await collections.create(name);
		try {
			// The picture LAST, because it goes on a row and the row was made by the line above.
			if (cover) await collections.uploadCover(made.id, cover);
			toasts.show([thing('collection', made.id, name), ' was added'], { tone: 'success' });
		} catch (error) {
			toasts.show(
				[thing('collection', made.id, name), " was added, but the picture couldn't be saved"],
				{ tone: 'error', partFailure: error }
			);
		}
		if (here()) await goto(`/collections/${made.id}`);
	}
</script>

<NewEntity
	noun="Collection"
	{crumbs}
	picture={session.isAdmin}
	oncreate={create}
	oncancel={() => void leaveFor('/collections')}
/>
