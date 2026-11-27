        function handleNumericSliderInput(e) {
            const input = e.target;
            const control = input.dataset.control;
            const min = parseFloat(input.min);
            const max = parseFloat(input.max);
            const step = parseFloat(input.step);
            let value = parseFloat(input.value);
            if (isNaN(value)) value = min;
            value = Math.round(value / step) * step;
            value = Math.max(min, Math.min(max, value));
            input.value = value;
            const numberInput = input.parentElement.querySelector(`.wb-numeric-slider-value[data-control="${control}"]`);
            if (numberInput) numberInput.value = value;
            syncNumericSliderPair(control, value);
            updateEnemyNumericModel(control, value);
            markPreviewOutdated();
        }

        function handleNumericInputChange(e) {
            const input = e.target;
            const control = input.dataset.control;
            const min = parseFloat(input.min);
            const max = parseFloat(input.max);
            const step = parseFloat(input.step);
            let value = parseInt(input.value, 10);
            if (isNaN(value)) value = min;
            value = Math.max(min, Math.min(max, value));
            const slider = input.parentElement.querySelector(`.wb-numeric-slider-input[data-control="${control}"]`);
            if (slider) slider.value = value;
            input.value = value;
            if (!['evolution_time_factor', 'evolution_destroy_factor', 'evolution_pollution_factor'].includes(control)) {
                value = Math.round(value / step) * step;
                if (slider) slider.value = value;
                input.value = value;
            }
            syncNumericSliderPair(control, value);
            updateEnemyNumericModel(control, value);
            markPreviewOutdated();
        }

        function syncNumericSliderPair(control, value) {
            const pairMap = {
                'expansion_min_group_size': 'expansion_max_group_size',
                'expansion_max_group_size': 'expansion_min_group_size',
                'expansion_min_cooldown': 'expansion_max_cooldown',
                'expansion_max_cooldown': 'expansion_min_cooldown'
            };
            const pairControl = pairMap[control];
            if (!pairControl) return;

            const pairInput = document.querySelector(`.wb-numeric-slider-input[data-control="${pairControl}"]`);
            const pairNumberInput = document.querySelector(`.wb-numeric-slider-value[data-control="${pairControl}"]`);
            if (!pairInput) return;

            const pairValue = parseFloat(pairInput.value);
            const pairMin = parseFloat(pairInput.min);
            const pairMax = parseFloat(pairInput.max);
            const pairStep = parseFloat(pairInput.step);

            let newPairValue = pairValue;
            if (control.includes('min')) {
                if (value > pairValue) {
                    newPairValue = Math.min(value, pairMax);
                }
            } else {
                if (value < pairValue) {
                    newPairValue = Math.max(value, pairMin);
                }
            }

            newPairValue = Math.round(newPairValue / pairStep) * pairStep;
            newPairValue = Math.max(pairMin, Math.min(pairMax, newPairValue));

            if (newPairValue !== pairValue) {
                pairInput.value = newPairValue;
                if (pairNumberInput) pairNumberInput.value = newPairValue;
            }
            if (newPairValue !== pairValue) {
                pairInput.value = newPairValue;
                if (pairNumberInput) pairNumberInput.value = newPairValue;
            }
        }

        function updateMapGenSetting(key, value) {
            if (!wbState.worldConfig.settings) {
                wbState.worldConfig.settings = {};
            }
            wbState.worldConfig.settings[key] = value;
            markPreviewOutdated();
        }

        function updateMapSetting(path, value) {
            if (!wbState.worldConfig.map_settings) {
                wbState.worldConfig.map_settings = {};
            }
            const parts = path.split('.');
            let obj = wbState.worldConfig.map_settings;
            for (let i = 0; i < parts.length - 1; i++) {
                if (!obj[parts[i]]) {
                    obj[parts[i]] = {};
                }
                obj = obj[parts[i]];
            }
            obj[parts[parts.length - 1]] = value;
            markPreviewOutdated();
        }

        function ensureAutoplaceControl(controlId) {
            if (!wbState.worldConfig.settings) {
                wbState.worldConfig.settings = {};
            }
            if (!wbState.worldConfig.settings.autoplace_controls) {
                wbState.worldConfig.settings.autoplace_controls = {};
            }
            if (!wbState.worldConfig.settings.autoplace_controls[controlId]) {
                wbState.worldConfig.settings.autoplace_controls[controlId] = { frequency: 1, size: 1, richness: 1 };
            }
            return wbState.worldConfig.settings.autoplace_controls[controlId];
        }

        function updateEnemyNumericModel(control, value) {
            const expansionMap = {
                'expansion_max_distance': 'enemy_expansion.max_expansion_distance',
                'expansion_min_group_size': 'enemy_expansion.settler_group_min_size',
                'expansion_max_group_size': 'enemy_expansion.settler_group_max_size',
                'expansion_min_cooldown': 'enemy_expansion.min_expansion_cooldown',
                'expansion_max_cooldown': 'enemy_expansion.max_expansion_cooldown'
            };
            const evolutionMap = {
                'evolution_time_factor': 'enemy_evolution.time_factor',
                'evolution_destroy_factor': 'enemy_evolution.destroy_factor',
                'evolution_pollution_factor': 'enemy_evolution.pollution_factor'
            };
            const path = expansionMap[control] || evolutionMap[control];
            if (!path) return;
            updateMapSetting(path, value);
        }

        function initEnemyTabControls() {
            const enemyBasesCheckbox = document.querySelector('[data-control="enemy_bases_enabled"]');
            if (enemyBasesCheckbox) {
                enemyBasesCheckbox.addEventListener('change', handleEnemyBasesToggle);
                handleEnemyBasesToggle();
            }

            const enemyBasesFrequency = document.querySelector('.wb-table-discrete-input[data-control="enemy_bases_frequency"]');
            const enemyBasesSize = document.querySelector('.wb-table-discrete-input[data-control="enemy_bases_size"]');
            if (enemyBasesFrequency) {
                enemyBasesFrequency.addEventListener('input', handleEnemyBaseSliderChange);
                enemyBasesFrequency.addEventListener('change', handleEnemyBaseSliderChange);
            }
            if (enemyBasesSize) {
                enemyBasesSize.addEventListener('input', handleEnemyBaseSliderChange);
                enemyBasesSize.addEventListener('change', handleEnemyBaseSliderChange);
            }

            const glebaEnemyBasesCheckbox = document.querySelector('[data-control="gleba_enemy_bases_enabled"]');
            if (glebaEnemyBasesCheckbox) {
                glebaEnemyBasesCheckbox.addEventListener('change', handleGlebaEnemyBasesToggle);
                handleGlebaEnemyBasesToggle();
            }

            const glebaFrequency = document.querySelector('.wb-table-discrete-input[data-control="gleba_enemy_bases_frequency"]');
            const glebaSize = document.querySelector('.wb-table-discrete-input[data-control="gleba_enemy_bases_size"]');
            if (glebaFrequency) {
                glebaFrequency.addEventListener('input', handleGlebaEnemyBaseSliderChange);
                glebaFrequency.addEventListener('change', handleGlebaEnemyBaseSliderChange);
            }
            if (glebaSize) {
                glebaSize.addEventListener('input', handleGlebaEnemyBaseSliderChange);
                glebaSize.addEventListener('change', handleGlebaEnemyBaseSliderChange);
            }

            const noEnemies = document.querySelector('[data-control="no_enemies"]');
            if (noEnemies) {
                noEnemies.addEventListener('change', (e) => {
                    updateMapGenSetting('no_enemies_mode', e.target.checked);
                });
            }

            const peacefulMode = document.querySelector('[data-control="peaceful_mode"]');
            if (peacefulMode) {
                peacefulMode.addEventListener('change', (e) => {
                    updateMapGenSetting('peaceful_mode', e.target.checked);
                });
            }

            const expansionEnabled = document.querySelector('[data-control="expansion_enabled"]');
            if (expansionEnabled) {
                expansionEnabled.addEventListener('change', (e) => {
                    updateMapSetting('enemy_expansion.enabled', e.target.checked);
                });
            }

            const evolutionEnabled = document.querySelector('[data-control="evolution_enabled"]');
            if (evolutionEnabled) {
                evolutionEnabled.addEventListener('change', (e) => {
                    updateMapSetting('enemy_evolution.enabled', e.target.checked);
                });
            }

            const startingArea = document.querySelector('.wb-table-discrete-input[data-control="starting_area_size"]');
            if (startingArea) {
                startingArea.addEventListener('input', handleStartingAreaChange);
                startingArea.addEventListener('change', handleStartingAreaChange);
            }
        }

        function handleEnemyBasesToggle() {
            const checkbox = document.querySelector('[data-control="enemy_bases_enabled"]');
            if (!checkbox) return;
            const enabled = checkbox.checked;
            const control = ensureAutoplaceControl('enemy-base');

            if (enabled) {
                const prev = wbState.enemyBasesPreviousValues || { frequency: 1, size: 1, richness: 1 };
                control.frequency = prev.frequency != null ? prev.frequency : 1;
                control.size = prev.size != null ? prev.size : 1;
                control.richness = prev.richness != null ? prev.richness : 1;
            } else {
                wbState.enemyBasesPreviousValues = { ...control };
                control.size = 0;
            }

            document.querySelectorAll('.wb-table-discrete-input[data-control^="enemy_bases_"]').forEach(slider => {
                slider.disabled = !enabled;
                const ctrl = slider.dataset.control;
                const field = ctrl.replace('enemy_bases_', '');
                const val = control[field] != null ? control[field] : 1;
                slider.value = factorioValueToIndex(val);
                const span = slider.parentElement.querySelector(`.wb-table-value[data-control="${ctrl}"]`);
                if (span) span.textContent = factorioIndexToLabel(factorioValueToIndex(val));
            });
        }

        function handleGlebaEnemyBasesToggle() {
            const checkbox = document.querySelector('[data-control="gleba_enemy_bases_enabled"]');
            if (!checkbox) return;
            const enabled = checkbox.checked;
            const control = ensureAutoplaceControl('gleba_enemy_base');

            if (enabled) {
                const prev = wbState.glebaEnemyBasesPreviousValues || { frequency: 1, size: 1, richness: 1 };
                control.frequency = prev.frequency != null ? prev.frequency : 1;
                control.size = prev.size != null ? prev.size : 1;
                control.richness = prev.richness != null ? prev.richness : 1;
            } else {
                wbState.glebaEnemyBasesPreviousValues = { ...control };
                control.size = 0;
            }

            document.querySelectorAll('.wb-table-discrete-input[data-control^="gleba_enemy_bases_"]').forEach(slider => {
                slider.disabled = !enabled;
                const ctrl = slider.dataset.control;
                const field = ctrl.replace('gleba_enemy_bases_', '');
                const val = control[field] != null ? control[field] : 1;
                slider.value = factorioValueToIndex(val);
                const span = slider.parentElement.querySelector(`.wb-table-value[data-control="${ctrl}"]`);
                if (span) span.textContent = factorioIndexToLabel(factorioValueToIndex(val));
            });
        }

        function handleEnemyBaseSliderChange(e) {
            const input = e.target;
            const control = input.dataset.control;
            const field = control.replace('enemy_bases_', '');
            const index = parseInt(input.value, 10);
            const value = factorioIndexToValue(index);

            const span = input.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
            if (span) span.textContent = factorioIndexToLabel(index);

            const autoplace = ensureAutoplaceControl('enemy-base');
            autoplace[field] = value;
            markPreviewOutdated();
        }

        function handleGlebaEnemyBaseSliderChange(e) {
            const input = e.target;
            const control = input.dataset.control;
            const field = control.replace('gleba_enemy_bases_', '');
            const index = parseInt(input.value, 10);
            const value = factorioIndexToValue(index);

            const span = input.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
            if (span) span.textContent = factorioIndexToLabel(index);

            const autoplace = ensureAutoplaceControl('gleba_enemy_base');
            autoplace[field] = value;
            markPreviewOutdated();
        }

        function handleStartingAreaChange(e) {
            const input = e.target;
            const control = input.dataset.control;
            const index = parseInt(input.value, 10);
            const value = factorioIndexToValue(index);

            const span = input.parentElement.querySelector(`.wb-table-value[data-control="${control}"]`);
            if (span) span.textContent = factorioIndexToLabel(index);

            updateMapGenSetting('starting_area', value);
        }

        function initNumericSliders() {
            document.querySelectorAll('.wb-numeric-slider-input').forEach(input => {
                input.addEventListener('input', handleNumericSliderInput);
                input.addEventListener('change', handleNumericSliderInput);
            });
            document.querySelectorAll('.wb-numeric-slider-value').forEach(input => {
                input.addEventListener('change', handleNumericInputChange);
            });
        }

        function initEnemyTabToggles() {
            const toggleMap = {
                'expansion_enabled': 'expansion',
                'evolution_enabled': 'evolution',
            };
            Object.entries(toggleMap).forEach(([checkboxControl, groupName]) => {
                const checkbox = document.querySelector(`[data-control="${checkboxControl}"]`);
                const group = document.querySelector(`[data-group="${groupName}"]`);
                if (!checkbox || !group) return;
                const toggle = () => {
                    const inputs = group.querySelectorAll('input[type="range"], input[type="number"]');
                    inputs.forEach(input => {
                        input.disabled = !checkbox.checked;
                    });
                };
                checkbox.addEventListener('change', toggle);
                toggle();
            });
        }

        function initAdvancedTabControls() {
            const pollutionCheckbox = document.querySelector('[data-control="advanced_pollution_enabled"]');
            if (pollutionCheckbox) {
                pollutionCheckbox.checked = true;
                pollutionCheckbox.addEventListener('change', (e) => {
                    updateMapSetting('pollution.enabled', e.target.checked);
                });
            }

            document.querySelectorAll('.wb-advanced-slider-input').forEach(input => {
                input.addEventListener('input', handleAdvancedSliderInput);
                input.addEventListener('change', handleAdvancedSliderInput);
            });
            document.querySelectorAll('.wb-advanced-numeric-value').forEach(input => {
                input.addEventListener('change', handleAdvancedNumericInputChange);
            });
        }

        const ADVANCED_CONTROL_MAP = {
            'advanced_map_width': { path: 'width', target: 'map_gen', convert: (v) => v },
            'advanced_map_height': { path: 'height', target: 'map_gen', convert: (v) => v },
            'advanced_technology_price_multiplier': { path: 'difficulty_settings.technology_price_multiplier', target: 'map_settings', convert: (v) => v },
            'advanced_pollution_absorption_modifier': { path: 'pollution.ageing', target: 'map_settings', convert: (v) => v / 100 },
            'advanced_pollution_attack_cost_modifier': { path: 'pollution.enemy_attack_pollution_consumption_modifier', target: 'map_settings', convert: (v) => v / 100 },
            'advanced_pollution_min_damage_trees': { path: 'pollution.min_pollution_to_damage_trees', target: 'map_settings', convert: (v) => v },
            'advanced_pollution_absorbed_per_damaged_tree': { path: 'pollution.pollution_restored_per_tree_damage', target: 'map_settings', convert: (v) => v },
            'advanced_pollution_diffusion_ratio': { path: 'pollution.diffusion_ratio', target: 'map_settings', convert: (v) => v / 100 },
            'advanced_asteroids_spawning_rate': { path: 'asteroids.spawning_rate', target: 'map_settings', convert: (v) => v / 100 },
            'advanced_decay_rate': { path: 'difficulty_settings.spoil_time_modifier', target: 'map_settings', convert: (v) => v / 100 },
        };

        function saveAdvancedControlValue(control, value) {
            const mapping = ADVANCED_CONTROL_MAP[control];
            if (!mapping) return;
            const converted = mapping.convert(value);
            if (mapping.target === 'map_gen') {
                updateMapGenSetting(mapping.path, converted);
            } else {
                updateMapSetting(mapping.path, converted);
            }
        }

        function handleAdvancedSliderInput(e) {
            const input = e.target;
            const control = input.dataset.control;
            const min = parseFloat(input.min);
            const max = parseFloat(input.max);
            const step = parseFloat(input.step);
            let value = parseFloat(input.value);
            if (isNaN(value)) value = min;
            value = Math.round(value / step) * step;
            value = Math.max(min, Math.min(max, value));
            input.value = value;
            const numberInput = document.querySelector(`.wb-advanced-numeric-value[data-control="${control}"]`);
            if (numberInput) numberInput.value = value;
            saveAdvancedControlValue(control, value);
            markPreviewOutdated();
        }

        function handleAdvancedNumericInputChange(e) {
            const input = e.target;
            const control = input.dataset.control;
            const min = parseFloat(input.min);
            const max = parseFloat(input.max);
            const step = parseFloat(input.step);
            let value = parseInt(input.value, 10);
            if (isNaN(value)) value = min;
            value = Math.max(min, Math.min(max, value));
            const slider = document.querySelector(`.wb-advanced-slider-input[data-control="${control}"]`);
            if (slider) slider.value = value;
            input.value = value;
            saveAdvancedControlValue(control, value);
            markPreviewOutdated();
        }

