-- 01_default_assumptions.sql
-- Seed baseline global reference assumptions into the PostgreSQL database.
-- Idempotent: checks for existence before inserting to prevent duplicate records.

DO $$
BEGIN
    -- 1. Waste: packaging_cup_per_person
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'packaging_cup_per_person'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'WASTE',
            'packaging_cup_per_person',
            '1',
            'items/person',
            'REFERENCE',
            'Standard single-service beverage cup allocation per attendee',
            0.85,
            'Campus catering baseline: 1 cup per attendee per beverage service (docs/modules/README.md)'
        );
    END IF;

    -- 2. Waste: reusable_ratio_cup
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'reusable_ratio_cup'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'WASTE',
            'reusable_ratio_cup',
            '0.40',
            'ratio',
            'REFERENCE',
            'Baseline ratio of reusable cups/washware available at campus events',
            0.80,
            'Campus dining inventory benchmark: 40% reusable drinkware inventory'
        );
    END IF;

    -- 3. Waste: packaging_plate_per_person
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'packaging_plate_per_person'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'WASTE',
            'packaging_plate_per_person',
            '1',
            'items/person',
            'REFERENCE',
            'Standard meal plate allocation per attendee per meal',
            0.85,
            'Campus catering baseline: 1 plate per attendee per meal'
        );
    END IF;

    -- 4. Waste: reusable_ratio_plate
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'reusable_ratio_plate'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'WASTE',
            'reusable_ratio_plate',
            '0.40',
            'ratio',
            'REFERENCE',
            'Baseline reusable dishware plate proportion for campus events',
            0.80,
            'Campus sustainability operations benchmark: 40% reusable washware / plates'
        );
    END IF;

    -- 5. Waste: plastic_water_bottle_per_person
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'plastic_water_bottle_per_person'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'WASTE',
            'plastic_water_bottle_per_person',
            '1',
            'items/person',
            'REFERENCE',
            'Baseline plastic water bottle distribution per attendee',
            0.85,
            'Campus event baseline: 1 water bottle per attendee when bulk refill stations are not specified'
        );
    END IF;

    -- 6. Food: meal_participation_rate_default
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'meal_participation_rate_default'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'FOOD',
            'meal_participation_rate_default',
            '1.0',
            'ratio',
            'REFERENCE',
            'Default meal participation rate',
            0.90,
            'Standard full attendee catering participation heuristic'
        );
    END IF;

    -- 7. Food: meal_cost_per_serving_default
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'meal_cost_per_serving_default'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'FOOD',
            'meal_cost_per_serving_default',
            '150.00',
            'INR',
            'REFERENCE',
            'Standard campus catering cost per meal serving',
            0.85,
            'Campus dining contract base catering rate'
        );
    END IF;

    -- 8. Food: food_waste_percentage
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'food_waste_percentage'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'FOOD',
            'food_waste_percentage',
            '0.10',
            'ratio',
            'REFERENCE',
            'Standard catering surplus buffer food waste rate',
            0.80,
            'Institutional catering overage average'
        );
    END IF;

    -- 9. Food: food_serving_weight_kg_default
    IF NOT EXISTS (
        SELECT 1 FROM assumptions 
        WHERE event_id IS NULL AND parameter = 'food_serving_weight_kg_default'
    ) THEN
        INSERT INTO assumptions (category, parameter, value, unit, source_type, description, confidence, reference_notes)
        VALUES (
            'FOOD',
            'food_serving_weight_kg_default',
            '0.35',
            'kg',
            'REFERENCE',
            'Standard adult meal portion weight',
            0.85,
            'Dietary guidelines average cooked lunch/dinner portion'
        );
    END IF;
END $$;
