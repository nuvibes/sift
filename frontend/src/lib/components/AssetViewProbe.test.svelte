<script lang="ts" module>
	export const showing = $state({ id: 'a-1' });

	export const wentAway = $state({ ids: [] as string[] });
</script>

<script lang="ts">
	import AssetView from './AssetView.svelte';
</script>

<AssetView id={showing.id} ongone={(gone) => wentAway.ids.push(gone)} />
