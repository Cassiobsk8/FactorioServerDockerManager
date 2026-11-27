        const wbState = {
            worldConfig: {
                world_name: '',
                seed: null,
                random_seed: true,
                planet: 'nauvis',
                settings: {},
                map_settings: {},
            },
            preview: {
                hash: null,
                config: null,
                isLoading: false,
                autoUpdate: false,
                autoUpdateTimer: null,
                pendingAutoUpdate: false,
            },
            resourceFields: [],
            terrainFeatureFields: [],
            resourcePreviousValues: {},
            enemyBasesPreviousValues: {},
            glebaEnemyBasesPreviousValues: {},
            ui: {
                factorioValid: true,
            },
        };

        const FACTORIO_SLIDER_VALUES = [0.166666667, 0.25, 0.333333333, 0.5, 0.75, 1, 1.333333333, 1.5, 2, 3, 4, 6];
        const FACTORIO_SLIDER_LABELS = ['17%', '25%', '33%', '50%', '75%', '100%', '133%', '150%', '200%', '300%', '400%', '600%'];

        function factorioValueToIndex(value) {
            if (typeof value !== 'number' || !isFinite(value)) return 5;
            let closestIndex = 0;
            let closestDiff = Math.abs(FACTORIO_SLIDER_VALUES[0] - value);
            for (let i = 1; i < FACTORIO_SLIDER_VALUES.length; i++) {
                const diff = Math.abs(FACTORIO_SLIDER_VALUES[i] - value);
                if (diff < closestDiff) {
                    closestDiff = diff;
                    closestIndex = i;
                }
            }
            return closestIndex;
        }

        function factorioIndexToValue(index) {
            const i = Math.max(0, Math.min(11, Math.round(index)));
            return FACTORIO_SLIDER_VALUES[i];
        }

        function factorioIndexToLabel(index) {
            const i = Math.max(0, Math.min(11, Math.round(index)));
            return FACTORIO_SLIDER_LABELS[i];
        }

        // Factorio's "Scale" slider (terrain category, moisture, terrain type) is the
        // inverse of the frequency written to map-gen-settings.json.
        const TERRAIN_SCALE_CONTROLS = new Set([
            'water', 'trees', 'rocks', 'starting_area_moisture',
            'vulcanus_volcanism', 'gleba_water', 'gleba_plants', 'fulgora_islands',
        ]);

        function scaleToFrequency(scale) {
            return scale > 0 ? Number((1 / scale).toPrecision(6)) : 1;
        }

        function frequencyToScale(frequency) {
            return frequency > 0 ? 1 / frequency : 1;
        }

        function isScaleControl(resourceId, control) {
            return control === 'frequency' && TERRAIN_SCALE_CONTROLS.has(resourceId);
        }

        // Slider index <-> value stored in autoplace_controls (handles Scale inversion).
        function controlValueToIndex(resourceId, control, value) {
            const display = isScaleControl(resourceId, control) ? frequencyToScale(value) : value;
            return factorioValueToIndex(display);
        }

        function indexToControlValue(resourceId, control, index) {
            const display = factorioIndexToValue(index);
            return isScaleControl(resourceId, control) ? scaleToFrequency(display) : display;
        }

        // UI unit -> map-settings.json value (same units as the official map generator GUI).
        const TICKS_PER_MINUTE = 3600;
        const ENEMY_NUMERIC_CONTROLS = {
            'expansion_max_distance': { path: 'enemy_expansion.max_expansion_distance', toModel: (v) => v },
            'expansion_min_group_size': { path: 'enemy_expansion.settler_group_min_size', toModel: (v) => v },
            'expansion_max_group_size': { path: 'enemy_expansion.settler_group_max_size', toModel: (v) => v },
            'expansion_min_cooldown': { path: 'enemy_expansion.min_expansion_cooldown', toModel: (v) => Math.round(v * TICKS_PER_MINUTE) },
            'expansion_max_cooldown': { path: 'enemy_expansion.max_expansion_cooldown', toModel: (v) => Math.round(v * TICKS_PER_MINUTE) },
            'evolution_time_factor': { path: 'enemy_evolution.time_factor', toModel: (v) => Number((v * 1e-7).toPrecision(9)) },
            'evolution_destroy_factor': { path: 'enemy_evolution.destroy_factor', toModel: (v) => Number((v * 1e-5).toPrecision(9)) },
            'evolution_pollution_factor': { path: 'enemy_evolution.pollution_factor', toModel: (v) => Number((v * 1e-7).toPrecision(9)) },
        };

        const PLANET_ICONS = {
            'nauvis': '🌎',
            'vulcanus': '🌋',
            'gleba': '🌿',
            'fulgora': '⚡',
            'aquilo': '🧊'
        };

        function getPlanetDisplay(field) {
            const planets = field.planet_exclusive;
            if (planets && planets.length > 0) {
                const planet = planets[0];
                const icon = PLANET_ICONS[planet] || '';
                const name = planet.charAt(0).toUpperCase() + planet.slice(1);
                return { icon, name };
            }
            return { icon: PLANET_ICONS['nauvis'] || '🌎', name: 'Nauvis' };
        }

        function formatPlanet(field) {
            const { icon, name } = getPlanetDisplay(field);
            return `${icon} ${name}`;
        }

        function getAutoplaceControlDefaults(resourceId) {
            const field = [...wbState.resourceFields, ...wbState.terrainFeatureFields, ...wbState.cliffFields]
                .find(candidate => candidate.id === `autoplace_controls.${resourceId}`);
            const defaults = field && field.default;
            return defaults && typeof defaults === 'object' && !Array.isArray(defaults)
                ? { ...defaults }
                : {};
        }

        function isAutoplaceControlDisabled(values, controls) {
            return controls.every(control => values && [0, 'none'].includes(values[control]));
        }

        let worldBuilderInitialized = false;
        function generateRandomSeed() {
            return Math.floor(Math.random() * 1000000000);
        }

        function getCurrentConfig() {
            return { ...wbState.worldConfig };
        }

        function updateWorldConfig(partial) {
            if (partial.world_name !== undefined) {
                wbState.worldConfig.world_name = (partial.world_name || '').trim();
            }
            if (partial.seed !== undefined) {
                const trimmed = partial.seed == null ? null : String(partial.seed).trim();
                wbState.worldConfig.seed = trimmed;
                wbState.worldConfig.random_seed = !trimmed;
            }
            if (partial.planet !== undefined) {
                wbState.worldConfig.planet = partial.planet || 'nauvis';
            }
        }

