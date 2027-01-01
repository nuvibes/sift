<script lang="ts">
	import { wallHeld } from './TabLayer.svelte';

	const leaving = wallHeld();
</script>

<span class="probe" data-held={leaving()}></span>
