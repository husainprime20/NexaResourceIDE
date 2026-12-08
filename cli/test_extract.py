from core.qt_resources import find_registered_pools, extract_pool_resources
import os

pools = find_registered_pools("D:/BlueStacks_msi5/HD-Player.exe")
print(f"Found {len(pools)} pools")

out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "extracted_output")
os.makedirs(out_dir, exist_ok=True)

for i, pool in enumerate(pools):
    pool_dir = os.path.join(out_dir, f"pool_{i+1}")
    results = extract_pool_resources("D:/BlueStacks_msi5/HD-Player.exe", pool, pool_dir)
    print(f"Pool {i+1}: Extracted {len(results)} files to {pool_dir}")
    if results:
        print(f"  Sample: {results[0]['path']} ({results[0]['size']} bytes)")

