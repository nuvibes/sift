<script lang="ts">
	import RelatedWall from './RelatedWall.svelte';
	import UsernameLines from './UsernameLines.svelte';
	import { usernamesBy, type Username } from '$lib/people/usernames.svelte';
	import type { EntityKind } from '$lib/entity/related.svelte';

	interface Props {
		on: EntityKind;
		showing: 'sites' | 'people';
		usernames: Username[];
	}

	let { on, showing, usernames }: Props = $props();

	const filed = $derived(usernamesBy(usernames, showing === 'sites' ? 'site_id' : 'person_id'));
</script>

<RelatedWall {on} id="subject" {showing} title="Tab" icon="language">
	{#snippet under(row)}
		<UsernameLines usernames={filed.get(row.id) ?? []} />
	{/snippet}
</RelatedWall>
