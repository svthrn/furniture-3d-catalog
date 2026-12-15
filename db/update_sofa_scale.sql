BEGIN;
UPDATE model_files SET file_size_bytes = 3566308, sha256 = '22f4e56889ed7c3aae6f7453a7f9b5144b7daa945a5f05fedb2e6a1270a4e278'
WHERE model_id = 3 AND file_name = 'sofa.glb' AND sha256 = 'f2ff059c0037f8c72059611128605d00a2befedae69379486de8c9533f252c8f';
UPDATE model_files SET file_size_bytes = 5260059, sha256 = 'a0693c6f9576bb60a10af1942006e532bc9ad4d136995dac7067f26ce25cde71'
WHERE model_id = 3 AND file_name = 'sofa.usdz' AND sha256 = '2d952e0dc4a61dfcf9b5fa9470f9f9fa776c3e6dc9303072bc146936b4a3fc01';
COMMIT;
