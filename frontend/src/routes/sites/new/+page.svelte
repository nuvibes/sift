<script lang="ts">
	import { goto } from '$app/navigation';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import NewEntity from '$lib/components/entity/NewEntity.svelte';
	import { entityTags } from '$lib/entity/entity-tags.svelte';
	import { sites } from '$lib/people/people.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import Empty from '$lib/components/common/Empty.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';

	const crumbs = [{ label: 'Sites', href: '/sites' }, { label: 'New Site' }];

	const here = stillHere();

	async function create(draft: Record<string, unknown>, cover: File | null): Promise<void> {
		const name = String(draft.name);
		const links = ((draft.links as string[]) ?? []).map((one) => one.trim()).filter(Boolean);
		const notes = String(draft.details ?? '').trim() || null;
		const aliases = ((draft.aliases as string[]) ?? []).map((one) => one.trim()).filter(Boolean);
		const parent = String(draft.parent ?? '').trim() || null;
		const made = await sites.create(name, { notes, aliases, parent, links });
		try {
			for (const tag of (draft.tags as { id: string }[] | undefined) ?? []) {
				await entityTags.set('sites', made.id, tag.id, true);
			}
			if (cover) await sites.uploadCover(made.id, cover);
			toasts.show([thing('site', made.id, name), ' was added'], { tone: 'success' });
		} catch (error) {
			toasts.show(
				[thing('site', made.id, name), " was added, but some details couldn't be saved"],
				{
					tone: 'error',
					partFailure: error
				}
			);
		}
		if (here()) await goto(`/sites/${made.id}`);
	}
</script>

{#if session.isAdmin}
	<NewEntity
		subject="site"
		noun="Site"
		{crumbs}
		oncreate={create}
		oncancel={() => void leaveFor('/sites')}
	/>
{:else}
	<PageFrame {crumbs}>
		<Empty scope="page" icon="lock" title="Only admins can add Sites">
			Ask your admin to add one for you.
		</Empty>
	</PageFrame>
{/if}
