# Phase 3 — Milestone 3.2: Whole-Event Optimization Engine
## Technical Design & Architecture Specification (v3.4 — Final Approval)

**Status**: READY FOR DESIGN APPROVAL  
**Revision**: 3.4 (Final Budget Feasibility & Interval Bounds Correction)  
**Git Baseline Checkpoint**: `7bef358` (`Implement Phase 3.1 intelligent recommendation engine`)  
**Branch**: `feature/multi-plan`  
**Working Tree Status**: Verified Clean (Zero application source code modified, zero files staged)  
**Deliverable**: Master Technical Design Specification for Milestone 3.2

---

## 1. Document Control & Review Correction Matrix

This revision (v3.4) systematically incorporates all final design clarifications:

```text
+--------------------------------------------------------------------------------------------------------------------+
|                                    CORRECTION RESOLUTION MAPPING TABLE (v3.4)                                      |
+----+--------------------------------+------------------------------------------------------------------------------+
| #  | Review Finding                 | Resolution Applied in v3.4 Specification                                     |
+----+--------------------------------+------------------------------------------------------------------------------+
| 1  | Interval-based INFEASIBLE rule | ELIMINATED premature INFEASIBLE classification on point estimate alone.      |
|    | correction                     | Established interval reasoning [B_lower, B_upper]: INFEASIBLE requires the   |
|    |                                | defensible lower bound alone to exceed budget (B_lower > B_budget). When     |
|    |                                | B_lower <= B_budget < B_point, feasibility remains UNKNOWN, not INFEASIBLE.  |
+----+--------------------------------+------------------------------------------------------------------------------+
| 2  | Statistical percentiles vs.    | Explicitly distinguished statistical confidence bounds (e.g., 95th           |
|    | guaranteed upper bounds        | percentile) from guaranteed caps. Statistical percentiles are NEVER treated  |
|    |                                | as hard bounds or called mathematically guaranteed. Confidence level is      |
|    |                                | disclosed explicitly; probabilistic assessments presented separately from    |
|    |                                | FEASIBLE status. FEASIBLE requires true guaranteed conservative bounds.      |
+----+--------------------------------+------------------------------------------------------------------------------+
| 3  | Cost-Waste Balanced objective  | Re-confirmed Cost-Waste Balanced Plan uses strictly and exclusively two      |
|    | definition & separation        | dimensions: Total Event Cost (Z_cost, INR) and Generated Solid Waste Mass    |
|    |                                | (Z_waste_mass, kg). Single-Use Item Consumption (Z_single_use, item count)  |
|    |                                | remains an independent Pareto objective and is NEVER substituted into mass.  |
+----+--------------------------------+------------------------------------------------------------------------------+
| 4  | Missing and degenerate         | Documented exact behavior: if Z_cost or Z_waste_mass is unknown (None), no  |
|    | balanced normalization cases   | geometric score is calculated for that candidate. If one range is zero, uses |
|    |                                | documented median degenerate handling along varying axis. If BOTH ranges are |
|    |                                | zero, DOES NOT manufacture a balanced alternative. Deterministic tie-breaking|
|    |                                | cascade verified across all cases.                                           |
+----+--------------------------------+------------------------------------------------------------------------------+
| 5  | Three-state feasibility model  | Preserved three-state model (FEASIBLE / INFEASIBLE / UNKNOWN). Guaranteed    |
|    | & UI representation            | that PARTIALLY_KNOWN_UNRESOLVED and uncertainty-straddled intervals map to   |
|    |                                | UNKNOWN (never False or INFEASIBLE), preventing mislabeling as over-budget.  |
+----+--------------------------------+------------------------------------------------------------------------------+
| 6  | Dietary default visibility     | Re-confirmed 0.70 ratio strictly as an internal configured fallback for      |
|    | & organizer governance         | MIXED preference without an explicit ratio. Documented mandatory disclosure  |
|    |                                | in wizard UI/API, organizer review/override capability, strict precedence of |
|    |                                | organizer inputs, and zero silent modifications by the optimizer.            |
+----+--------------------------------+------------------------------------------------------------------------------+
| 7  | Excluded scope references      | Maintained total removal of permanently excluded environmental metrics.      |
|    |                                | Specification simply describes actual scope: physical solid waste reduction, |
|    |                                | food-waste reduction, reusable tableware, and whole-event cost tracking.    |
+----+--------------------------------+------------------------------------------------------------------------------+
| 8  | Minimum-budget terminology     | Retained strict separation of known_cost_subtotal (deterministic lower       |
|    | & data fields                  | bound), unpriced_mandatory_dependencies, and minimum_budget_status. Summing  |
|    |                                | priced items produces a lower bound, not an estimated total minimum budget.  |
+----+--------------------------------+------------------------------------------------------------------------------+
| 9  | Qualified infeasibility        | Separated EXHAUSTIVE_SEARCH_NO_FEASIBLE (domain Ω exhaustively searched,     |
|    | claims                         | Ω_feas = ∅) from INCOMPLETE_SEARCH_NO_FEASIBLE (search truncated or sampled).|
+----+--------------------------------+------------------------------------------------------------------------------+
| 10 | Project invariants             | Preserved 3 execution phases (Pre-Event, During-Event, Post-Event), pure     |
|    |                                | software-only architecture, zero paid APIs, and zero schema migrations.      |
+----+--------------------------------+------------------------------------------------------------------------------+
```

---

## 2. Executive Summary & Objective

In Phase 1, Phase 2, and Phase 3.1, the application established:
1. A **deterministic financial engine** (`CostCalculator`, `CostService`, `BudgetService`, `PricingService`) with strict pricing provenance, unit multipliers, itemized taxes, fees, and contingency margins.
2. Domain-specific calculation engines for **Food Planning** (portion scaling, meal types, vegetarian ratios, food waste) and **Waste Planning** (tableware reusability, single-use item minimization, physical plastic elimination).
3. A **Phase 3.1 Recommendation Engine** providing localized in-memory advice and organizer-approved atomic actions.
4. An initial **Planning Orchestrator** capable of generating candidate configurations based on simple food and packaging variations.

### The Architectural Problem in Existing Plan Generation
Currently, candidate generation in `candidate_generator.py` operates as an isolated variation of food menus and tableware ratios, treating venue, equipment, audio-visual, logistics, and scheduling as **static, passive background costs** (`shared_fixed_costs`). There is no holistic coordinator that:
- Optimizes **equipment and station provisioning** based on verified assumptions and attendee requirements.
- Analyzes **cross-category budget reallocation** (e.g., reallocating verified savings from bulk hydration into higher-quality reusable tableware rental or venue extension) with whole-event feasibility guarantees.
- Coordinates **event duration, meal schedules, and turnaround logistics** (e.g., dishwashing turnaround times, setup/cleanup labor, operational window constraints).
- Systematically explores the **multi-objective Pareto frontier** across the entire event instead of hardcoding heuristic candidate templates.

### The Milestone 3.2 Solution
Milestone 3.2 builds a **Whole-Event Optimization Engine** that:
- Coordinates decision variables across **all 14 event expenditure categories**.
- Balances 5 concrete, non-arbitrary objectives without artificial scores.
- Enforces strict hard constraints (budget ceilings, venue capacities, dietary mandates, verified quotations).
- Generates genuinely distinct, Pareto-efficient plan alternatives.
- Delivers complete mathematical explainability and cross-category trade-off transparency.
- Focuses strictly on the active project domain: physical solid waste reduction, food-waste reduction, reusable materials, and procurement cost optimization.

---

## 3. Data Provenance, Assumption Audit & Semantic Rules

### 3.1 Strict 4-Tier Data Resolution Precedence
The optimizer resolves parameters through the existing `AssumptionResolver` using this strict hierarchy:

```mermaid
flowchart TD
    Tier1["Tier 1: Explicit Organizer Inputs<br/>(Meal participation, custom ratios, confirmed vendor quotes, fixed windows)"]
    Tier2["Tier 2: Event-Specific Stored Assumptions<br/>(Database assumptions associated with event_id)"]
    Tier3["Tier 3: Verified Global Reference Benchmarks<br/>(DEFAULT_REFERENCE_ASSUMPTIONS with provenance)"]
    Tier4["Tier 4: Explicit Unresolved State<br/>(Parameter flagged as missing/None; defaults are NEVER invented)"]

    Tier1 -->|If missing| Tier2
    Tier2 -->|If missing| Tier3
    Tier3 -->|If missing| Tier4
```

### 3.2 Comprehensive Audit of Reference Defaults
Every baseline default utilized by the optimizer has been inspected in `backend/app/planning/assumption_engine/defaults.py` to establish its true provenance:

```text
+----------------------------------------------------------------------------------------------------+
|                                    ASSUMPTION PROVENANCE & BOUNDARY AUDIT                                          |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| Parameter Key                      | Value | Unit    | Provenance Classification  | Intended Meaning & Boundary    |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| dietary_vegetarian_ratio_default   | 0.70  | ratio   | Configured App Default     | Internal programmatic fallback |
|                                    |       |         | (Unverified Internal)      | when preference is MIXED and   |
|                                    |       |         |                            | organizer has not provided a   |
|                                    |       |         |                            | ratio. NOT an empirical campus |
|                                    |       |         |                            | demographic survey. Never      |
|                                    |       |         |                            | overrides organizer inputs.    |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| meal_participation_rate_default    | 1.0   | ratio   | Configured App Default     | Baseline full-headcount catering|
|                                    |       |         | (Heuristic Baseline)       | convention (100% headcount     |
|                                    |       |         |                            | budgeted). Never unilaterally  |
|                                    |       |         |                            | reduced by the optimizer.      |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| food_waste_percentage              | 0.10  | ratio   | Configured App Default     | Rule-of-thumb overage buffer   |
|                                    |       |         | (Rule-of-Thumb)            | for catering preparation (10%).|
|                                    |       |         |                            | Not an empirical waste audit.  |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| food_serving_weight_kg_default     | 0.35  | kg      | Configured App Default     | Standard adult meal portion    |
|                                    |       |         | (Portion Heuristic)        | baseline assumption for cooked |
|                                    |       |         |                            | lunch/dinner.                  |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| setup_duration_minutes_default     | 60    | minutes | Configured Operational     | Standard pre-event hall prep   |
|                                    |       |         | Default (Buffer Heuristic) | buffer when organizer provides |
|                                    |       |         |                            | no schedule constraints.       |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| cleanup_duration_minutes_default   | 45    | minutes | Configured Operational     | Standard post-event teardown   |
|                                    |       |         | Default (Buffer Heuristic) | buffer when organizer provides |
|                                    |       |         |                            | no schedule constraints.       |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| packaging_plate_per_person         | 1     | item    | Configured App Default     | Baseline 1 plate per attendee  |
|                                    |       |         | (Item Allocation Baseline) | per meal service session.      |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| reusable_ratio_plate               | 0.40  | ratio   | Configured App Default     | Baseline washware inventory    |
|                                    |       |         | (Inventory Baseline)       | ratio when organizer has no    |
|                                    |       |         |                            | specified preference.          |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| packaging_single_use_cost_plate    | 3.00  | INR     | Procurement Reference Rate | Catalog reference rate for     |
|                                    |       |         | (Campus Rate Baseline)     | disposable paper/bagasse plate.|
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| packaging_reusable_cost_plate      | 5.00  | INR     | Operational Reference Rate | Catalog reference rate for     |
|                                    |       |         | (Campus Rate Baseline)     | reusable plate rental & wash.  |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
| plastic_water_bottle_cost          | 10.00 | INR     | Procurement Reference Rate | Retail procurement rate for    |
|                                    |       |         | (Market Rate Baseline)     | single-use water bottles.      |
+------------------------------------+-------+---------+----------------------------+--------------------------------+
```

### 3.2.1 Mandatory Organizer Visibility & Governance for Dietary Default (`0.70`)
1. **Fallback Nature**: The value `0.70` (70% vegetarian / 30% non-vegetarian) is solely an internal configured application default in `defaults.py`, used as a programmatic fallback when an event selects `MIXED` dietary preference without configuring a specific ratio. It is **not** an empirical campus demographic benchmark.
2. **Explicit Organizer Disclosure**: The planning wizard UI and API responses MUST explicitly disclose the fallback whenever it is applied:
   - UI Banner/Notification: *"Mixed dietary preference selected: applying standard application default of 70% Vegetarian / 30% Non-Vegetarian. You may review and adjust this ratio below."*
   - API field:
     ```json
     "applied_defaults": [
       {
         "parameter": "dietary_vegetarian_ratio",
         "value": 0.70,
         "status": "APPLICATION_FALLBACK_DISCLOSED",
         "organizer_override_allowed": true
       }
     ]
     ```
3. **Review and Adjustment Rights**: Organizers have full visibility to review, edit, or override the ratio at any time in the planning wizard interface (e.g., custom 50/50, 80/20, or specific portion headcounts).
4. **Strict Precedence of Organizer Inputs**: If the organizer enters an explicit ratio (or edits the field), that explicit value becomes an inviolable Tier 1 input.
5. **Zero Silent Mutation Invariant**: The optimizer **never** silently modifies, scales, or overrides an explicit organizer preference. If the organizer selects 50% vegetarian, all candidate catering tiers are evaluated strictly with 50% vegetarian portions.

### 3.3 Unpriced Item & Missing Data Semantics
- **Rule of Pricing Integrity**: An unpriced item is **never treated as ₹0.00** unless an explicit quotation or catalog entry confirms a ₹0 cost (e.g., free campus venue).
- **Unresolved State**: If any mandatory item's price is missing across all tiers, `unit_price` and `total_cost` remain `None`.
- **Candidate Partitioning**:
  - $\mathcal{C}_{\text{complete}}$: Candidates where all mandatory line items have resolved, non-null prices.
  - $\mathcal{C}_{\text{partial}}$: Candidates where one or more mandatory line items have unresolved prices (`None`).
- **Impact on Feasibility**: Candidates in $\mathcal{C}_{\text{partial}}$ cannot be verified as budget-feasible. Their status is set to `PARTIAL`, they are excluded from the confirmed Pareto frontier, and they are flagged with `unpriced_mandatory_dependencies`.

### 3.4 Physical Waste Semantics & Double-Counting Prevention
- **3-State Waste Semantics**:
  1. `KNOWN_CALCULATED`: A valid numeric quantity derived from explicit inputs or verified assumptions.
  2. `UNKNOWN_UNCONFIGURED`: Stream was not configured or underlying parameters are missing. Evaluates to `None`. **Never** coerced to 0.
  3. `VERIFIED_ZERO`: Explicitly calculated as 0 (e.g. zero single-use cups when 100% reusable washware is selected).
- **Double-Counting Prevention in Single-Use Metric**:
  To prevent double-counting beverage cups or tableware that appear in both packaging and plastic streams, the single-use consumption metric is strictly partitioned into mutually exclusive categories:
  $$Z_{\text{single\_use}} = N_{\text{single\_use\_serviceware}} + N_{\text{bottled\_water}} + N_{\text{other\_non\_serviceware\_plastics}}$$
  where:
  - $N_{\text{single\_use\_serviceware}}$ includes disposable plates, cups, glasses, spoons, forks from `PackagingWasteSummary`.
  - $N_{\text{bottled\_water}}$ includes packaged water bottles from `PlasticWasteSummary`.
  - $N_{\text{other\_non\_serviceware\_plastics}}$ includes plastic bags and wrappers. Items typed as `PLASTIC_CUP` are routed to serviceware packaging to prevent duplicate summation.
- **Terminology Accuracy**: Generated physical waste is termed **"Generated Solid Packaging Waste"** and **"Unconsumed Food Waste Mass"**. The term "landfill waste" is eliminated because downstream sorting, composting, or recycling destinations are unverified.

---

## 4. Mathematical Optimization Model

```mermaid
flowchart TD
    subgraph MultiObjective["5 Mutually Grounded Whole-Event Objectives"]
        O1["Z_cost: Total Event Cost (INR ₹)<br/>[Minimization | Decimal]"]
        O2["Z_waste_mass: Solid Waste Mass (kg)<br/>[Minimization | Decimal]"]
        O3["Z_single_use: Single-Use Item Consumption (Items)<br/>[Minimization | Integer]"]
        O4["Z_station_variance: Station Adequacy Variance (Units)<br/>[Minimization | Integer | Conditional]"]
        O5["Z_preference: Preference Satisfaction (Vector)<br/>[Maximization | Lexicographic Tuple]"]
    end

    subgraph Evaluation["Evaluation & Verification Cascade"]
        E1["CostCalculator (Itemized Arithmetic, Taxes, Contingency)"]
        E2["FoodCalculator (Whole Portions, Dietary Ratios, Food Waste)"]
        E3["WasteCalculator (Tableware Splits, Disposables, Solid Mass)"]
        E4["ConstraintEvaluator (Hard Invariants & Soft Rules)"]
    end

    MultiObjective --> Evaluation
    Evaluation --> Filter["Hard Feasibility Filter (Budget, Venue, Diet, Headcount)"]
    Filter --> Pareto["Exact Non-Dominated Sorting (P_complete)"]
    Pareto --> Output["Representative Feasible Alternatives (1, 2, or 3 distinct plans)"]
```

### 4.1 Objective Definitions

#### Objective 1: Total Event Cost ($Z_{\text{cost}}$)
- **Mathematical Formula**:
  $$Z_{\text{cost}} = \sum_{i \in \text{Items}} \text{ItemTotal}_i + \sum_{i \in \text{Items}} \text{Tax}_i + \text{FlatFees} + \text{ContingencyAmount}$$
  executed via `CostCalculator.calculate_event_costs`.
- **Direction**: Minimized ($\min Z_{\text{cost}}$).
- **Type**: Soft Objective (and Hard Constraint bounded by $\le B_{\text{budget}}$ when budget is specified).
- **Units**: Indian Rupees ($\text{INR } ₹$), Decimal precision (2 decimal places).
- **Inputs**: Catering expenses (`FoodCalculator`), tableware rental vs purchase and hydration (`WasteCalculator`), and event cost items (venue, equipment, AV, logistics) resolved via `PricingService`.
- **Missing-Data Rule**: If any mandatory item's cost is `None`, $Z_{\text{cost}} = \text{None}$. The candidate is marked `PARTIAL` and cannot establish dominance.

#### Objective 2: Generated Solid Waste Mass ($Z_{\text{waste\_mass}}$)
- **Mathematical Formula**:
  $$Z_{\text{waste\_mass}} = W_{\text{food\_waste\_kg}} + \sum_{p \in \text{Packaging}} (\text{SingleUseCount}_p \times \text{ItemWeightKg}_p)$$
  where $W_{\text{food\_waste\_kg}} = \sum_{m \in \text{Meals}} (\text{SurplusServings}_m \times \text{ServingWeightKg}_m)$.
- **Direction**: Minimized ($\min Z_{\text{waste\_mass}}$).
- **Type**: Soft Objective.
- **Units**: Kilograms of physical solid waste ($kg$), Decimal precision (2 decimal places).
- **Inputs**: `FoodCalculator.estimated_waste_kg` and `WasteCalculator` packaging results $\times$ component weights.
- **Missing-Data Rule**: If portion weight or packaging weights are unconfigured, $Z_{\text{waste\_mass}} = \text{None}$. It is **never** coerced to 0 kg.

#### Objective 3: Single-Use Resource Consumption ($Z_{\text{single\_use}}$)
- **Mathematical Formula**:
  $$Z_{\text{single\_use}} = \sum_{p \in \text{Packaging}} \text{SingleUseQuantity}_p + \sum_{k \in \text{NonPackagingPlastics}} \text{PlasticItemQuantity}_k$$
- **Direction**: Minimized ($\min Z_{\text{single\_use}}$).
- **Type**: Soft Objective (Independent Pareto Dimension).
- **Units**: Integer count of disposable physical items (items).
- **Inputs**: `PackagingWasteSummary.total_single_use_items` and filtered non-serviceware plastic counts.
- **Independence Invariant**: This integer item count is strictly an independent objective. It is **never** substituted for or summed into waste mass ($Z_{\text{waste\_mass}}$).
- **Missing-Data Rule**: If packaging is unconfigured, evaluates to `None`.

#### Objective 4: Equipment & Station Adequacy Variance ($Z_{\text{station\_variance}}$)
- **Mathematical Formula**:
  $$Z_{\text{station\_variance}} = \sum_{s \in S_{\text{benchmarked}}} \left| N_s - \left\lceil \frac{N_{\text{attendees}}}{\text{BenchmarkRatio}_s} \right\rceil \right|$$
- **Direction**: Minimized ($\min Z_{\text{station\_variance}}$).
- **Type**: Soft Objective (Conditional).
- **Units**: Integer count of station deviation (units).
- **Conditionality**: Evaluated **only** when an explicit benchmark ratio exists in event assumptions for station type $s$.
- **Missing-Data Rule**: If no benchmark ratio exists, this objective evaluates to `None` (omitted from Pareto sorting) and station quantities are preserved as fixed organizer inputs. It is **never** reported as 0 variance when data is unknown.

#### Objective 5: Organizer Preference Satisfaction ($Z_{\text{preference}}$)
- **Mathematical Formula**:
  Lexicographic vector ordering:
  $$Z_{\text{preference}} = \left( \sum_{c \in C_{\text{PREFERRED}}} \mathbb{I}(\text{Satisfied}(c)), \quad \sum_{c \in C_{\text{FLEXIBLE}}} \mathbb{I}(\text{Satisfied}(c)) \right)$$
- **Direction**: Maximized ($\max Z_{\text{preference}}$).
- **Type**: Soft Objective.
- **Units**: Discrete integer tuple `(satisfied_preferred_count, satisfied_flexible_count)`.
- **Elimination of Arbitrary Weights**: Vector comparison replaces arbitrary scalar multipliers. A candidate satisfying $(2, 0)$ strictly dominates $(1, 3)$ because `PREFERRED` holds absolute priority over `FLEXIBLE`.
- **Missing-Data Rule**: If no non-mandatory constraints are defined, $Z_{\text{preference}} = (0, 0)$.

---

## 5. Constraint & Preference Semantics

The engine strictly distinguishes three tiers of constraints and preferences:

```text
+----------------------------------------------------------------------------------------------------+
|                                    CONSTRAINT HIERARCHY & RULES                                    |
+-------------------+--------------------+-----------------------------------------------------------+
| Tier              | System Enums       | Semantic Rules & Invariants                               |
+-------------------+--------------------+-----------------------------------------------------------+
| 1. Mandatory      | REQUIRED,          | Inviolable. Any candidate violating a mandatory rule is   |
|    Constraints    | NOT_ALLOWED,       | marked feasible = False and rejected from plan selection. |
|                   | BUDGET             | Includes budget ceiling, dietary restrictions, headcount  |
|                   |                    | portions, venue capacity, and confirmed quotes.           |
+-------------------+--------------------+-----------------------------------------------------------+
| 2. Preferred      | PREFERRED          | High-priority soft preferences. Guide Pareto optimization.|
|    Preferences    |                    | Must be satisfied whenever financially and operationally  |
|                   |                    | feasible. If conflicting with budget, relaxed with log.   |
+-------------------+--------------------+-----------------------------------------------------------+
| 3. Flexible       | FLEXIBLE           | Soft tie-breakers. Guide selection among non-dominated    |
|    Preferences    |                    | candidates. NEVER authorizes automatic modification of     |
|                   |                    | organizer inputs; changes require explicit confirmation.  |
+-------------------+--------------------+-----------------------------------------------------------+
```

---

## 6. Whole-Event Candidate Domain & Pareto Comparison

### 6.1 Bounded Candidate Search Domain ($\Omega$)
The search space $\Omega$ is defined as the Cartesian product of legitimate, bounded decision variables:

$$\Omega = \mathcal{D}_{\text{tableware}} \times \mathcal{D}_{\text{hydration}} \times \mathcal{D}_{\text{catering\_tier}} \times \mathcal{D}_{\text{equipment\_stations}}$$

Where:
- $\mathcal{D}_{\text{tableware}}$: $\{ \text{100\% Reusable}, \text{Hybrid 50/50}, \text{Single-Use} \}$ (filtered by `NOT_ALLOWED: SINGLE_USE` or `REQUIRED: REUSABLE`).
- $\mathcal{D}_{\text{hydration}}$: $\{ \text{Bulk Dispenser}, \text{Packaged Bottles} \}$ (filtered by plastic bans).
- $\mathcal{D}_{\text{catering\_tier}}$: $\{ \text{Standard Menu}, \text{Budget Menu} \}$ (filtered by dietary mandates; ratios and meals preserved).
- $\mathcal{D}_{\text{equipment\_stations}}$: Discrete integer allocations bounded within $\pm 1$ of benchmark capacity when assumptions exist.

### 6.2 Pareto Dominance with Incomplete Objectives
Let $\mathcal{M}$ be the set of active objectives. For candidates $A, B \in \mathcal{C}$:

1. **Complete Comparability**: Candidate $A$ dominates candidate $B$ ($A \succ B$) if and only if:
   $$\forall m \in \mathcal{M}, \quad Z_m(A) \neq \text{None} \land Z_m(B) \neq \text{None} \land Z_m(A) \text{ is at least as good as } Z_m(B)$$
   $$\exists m \in \mathcal{M}, \quad Z_m(A) \text{ is strictly better than } Z_m(B)$$
2. **Incomplete Evidence Invariant**: If for any active objective $m \in \mathcal{M}$, either $Z_m(A) = \text{None}$ or $Z_m(B) = \text{None}$:
   - **Dominance cannot be claimed**. Neither candidate dominates the other on incomplete evidence.
   - Unknown values are **never replaced with zero, mean, or arbitrary penalties**.
3. **Partitioning and Presentation**:
   - $\mathcal{P}_{\text{complete}}$: The non-dominated frontier computed strictly over $\mathcal{C}_{\text{complete}}$. Representative plan alternatives are selected from $\mathcal{P}_{\text{complete}}$.
   - $\mathcal{C}_{\text{partial}}$: Candidates with missing objectives that satisfy all known mandatory constraints are retained as **Conditional Alternatives**, explicitly itemizing uncalculated dimensions.
   - If $\mathcal{C}_{\text{complete}} = \emptyset$ (e.g. catalog prices are missing across all candidates), the engine reduces the active objective set to fully resolved dimensions, issues an explicit warning, and marks plan status as `PARTIAL`.

### 6.3 Deterministic Alternative Selection Algorithm & "Cost-Waste Balanced" Semantics
From the non-dominated Pareto frontier $\mathcal{P}_{\text{complete}}$, the engine extracts representative alternatives using deterministic mathematical selection rules without arbitrary weighted sums, hidden scoring formulas, or fabricated values:

#### Step 1: Pre-Selection Candidate Deduplication
Two candidates are duplicates if they share the identical decision vector $X = (x_{\text{tableware}}, x_{\text{hydration}}, x_{\text{menu}}, x_{\text{stations}})$. Duplicate configurations necessarily yield identical objective outcomes. The engine groups $\mathcal{P}_{\text{complete}}$ by configuration signature, retaining exactly one candidate per unique configuration.

#### Step 2: Cost-Optimal Alternative Selection ($c_{\text{cost}}$)
$$c_{\text{cost}} = \arg\min_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{cost}}(c)$$
- **Tie-Breaking Rule**: If multiple distinct configurations yield identical minimum cost $Z_{\text{cost}}$, break ties deterministically by:
  1. Minimizing generated solid packaging waste mass $Z_{\text{waste\_mass}}$ (if known);
  2. Minimizing independent single-use consumption $Z_{\text{single\_use}}$;
  3. Maximizing preferred constraint satisfaction $Z_{\text{preference}}$;
  4. Lowest canonical SHA-256 hash of the configuration vector.

#### Step 3: Waste-Optimal Alternative Selection ($c_{\text{waste}}$)
$$c_{\text{waste}} = \arg\min_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{waste\_mass}}(c)$$
- **Tie-Breaking Rule**: If multiple candidates achieve identical minimal waste mass:
  1. Minimizing total cost $Z_{\text{cost}}$;
  2. Minimizing independent single-use consumption $Z_{\text{single\_use}}$;
  3. Maximizing preferred constraint satisfaction $Z_{\text{preference}}$;
  4. Lowest canonical SHA-256 hash of the configuration vector.

#### Step 4: Frontier Geometry Analysis & "Cost-Waste Balanced" Alternative Selection
Let $\mathcal{P}_{\text{rem}} = \mathcal{P}_{\text{complete}} \setminus \{c_{\text{cost}}, c_{\text{waste}}\}$.

- **Strict Two-Dimensional Scope**:  
  The third alternative is explicitly defined as the **"Cost-Waste Balanced Plan"** ($c_{\text{cost\_waste\_balanced}}$). It represents a mathematical compromise situated on the Pareto frontier strictly and exclusively across two dimensions:
  1. **Total Event Cost ($Z_{\text{cost}}$, INR ₹)**
  2. **Generated Solid Waste Mass ($Z_{\text{waste\_mass}}$, kg)**  
  *Inviolable Rule*: Single-Use Resource Consumption ($Z_{\text{single\_use}}$, item count) is an independent objective (Objective 3) with different units; it is **never** substituted for or summed into waste mass in this distance calculation.

- **Dynamic Plan Count Sizing**:
  - **Case 1: Single Dominant Plan ($\| \{c_{\text{cost}}, c_{\text{waste}}\} \| = 1$)**  
    If $c_{\text{cost}} = c_{\text{waste}}$, a single configuration achieves both minimal cost and minimal waste mass across all non-dominated candidates.  
    **Result**: Exactly **1 plan** is returned (`Optimal Plan`). No secondary or synthetic plans are manufactured.
  - **Case 2: Pure Binary Trade-Off ($\| \{c_{\text{cost}}, c_{\text{waste}}\} \| = 2$ and $\mathcal{P}_{\text{rem}} = \emptyset$)**  
    Cost-Optimal and Waste-Optimal are distinct, but no intermediate candidate exists on the non-dominated frontier.  
    **Result**: Exactly **2 plans** are returned (`Cost-Optimal Plan` and `Waste-Optimal Plan`). The engine **does not manufacture a synthetic "Cost-Waste Balanced" plan**.

- **Case 3: Multi-Candidate Frontier ($\mathcal{P}_{\text{rem}} \neq \emptyset$)**:  
  One or more intermediate candidates exist on the frontier offering distinct trade-offs between cost and waste mass:
  1. **Range Calculation**:
     $$\Delta_{\text{cost}} = \max_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{cost}}(c) - \min_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{cost}}(c)$$
     $$\Delta_{\text{waste\_mass}} = \max_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{waste\_mass}}(c) - \min_{c \in \mathcal{P}_{\text{complete}}} Z_{\text{waste\_mass}}(c)$$
  2. **Missing Objective Values Rule**:  
     If for any candidate $c \in \mathcal{P}_{\text{rem}}$, either $Z_{\text{cost}}(c) = \text{None}$ or $Z_{\text{waste\_mass}}(c) = \text{None}$, **do not calculate a geometric balanced score for that candidate**. The candidate is excluded from normalized Euclidean comparison. Missing values are never imputed with zero, mean, or arbitrary penalties.
  3. **Degenerate Normalization Handling**:
     - *Subcase 3a: Both Ranges Non-Zero ($\Delta_{\text{cost}} > 0$ and $\Delta_{\text{waste\_mass}} > 0$)*:  
       Normalize each intermediate candidate $c \in \mathcal{P}_{\text{rem}}$ with known metrics:
       $$\bar{Z}_{\text{cost}}(c) = \frac{Z_{\text{cost}}(c) - \min Z_{\text{cost}}}{\Delta_{\text{cost}}}, \quad \bar{Z}_{\text{waste\_mass}}(c) = \frac{Z_{\text{waste\_mass}}(c) - \min Z_{\text{waste\_mass}}}{\Delta_{\text{waste\_mass}}}$$
       Compute Euclidean distance from the utopia point $(0, 0)$:
       $$D(c) = \sqrt{(\bar{Z}_{\text{cost}}(c))^2 + (\bar{Z}_{\text{waste\_mass}}(c))^2}$$
       $$c_{\text{cost\_waste\_balanced}} = \arg\min_{c \in \mathcal{P}_{\text{rem}}} D(c)$$
     - *Subcase 3b: Cost Varies, Waste Mass Constant ($\Delta_{\text{cost}} > 0$ and $\Delta_{\text{waste\_mass}} = 0$)*:  
       Waste mass does not vary across non-dominated alternatives. Normalization along waste mass is undefined ($0/0$). The candidate minimizing cost is already $c_{\text{cost}}$. If candidates remain in $\mathcal{P}_{\text{rem}}$, select the candidate at the median index when sorted along the varying $Z_{\text{cost}}$ axis.
     - *Subcase 3c: Waste Mass Varies, Cost Constant ($\Delta_{\text{cost}} = 0$ and $\Delta_{\text{waste\_mass}} > 0$)*:  
       Cost does not vary across non-dominated alternatives. Normalization along cost is undefined ($0/0$). The candidate minimizing waste mass is already $c_{\text{waste}}$. If candidates remain in $\mathcal{P}_{\text{rem}}$, select the candidate at the median index when sorted along the varying $Z_{\text{waste\_mass}}$ axis.
     - *Subcase 3d: Both Ranges Zero ($\Delta_{\text{cost}} = 0$ and $\Delta_{\text{waste\_mass}} = 0$)*:  
       Neither cost nor waste mass varies across non-dominated candidates. Normalization is completely impossible. **Do not manufacture a balanced alternative.** Return only the distinct non-dominated alternatives without an unverified balanced label.
  4. **What Happens When Cost or Waste Mass Cannot Be Normalized**:  
     If normalization cannot be performed (e.g., both ranges are zero, or all candidates in $\mathcal{P}_{\text{rem}}$ have missing objective values), **no defensible geometric compromise can be computed**. The engine dynamically returns only the available non-dominated alternatives ($c_{\text{cost}}$ and $c_{\text{waste}}$) without manufacturing an unverified "Cost-Waste Balanced" label.
  5. **Deterministic Tie-Breaking Cascade**:  
     If multiple intermediate candidates achieve identical distance $D(c)$ (or share the median position in degenerate cases):
     - 1. Maximizing preferred constraint satisfaction $Z_{\text{preference}}$ (lexicographically: `satisfied_preferred_count` first, then `satisfied_flexible_count`);
     - 2. Minimizing independent single-use consumption $Z_{\text{single\_use}}$ (integer item count);
     - 3. Minimizing station adequacy variance $Z_{\text{station\_variance}}$ (if evaluated);
     - 4. Minimizing raw numerical cost $Z_{\text{cost}}$;
     - 5. Lexicographically lowest canonical SHA-256 hash of configuration vector $X$.  
  **Result**: When Subcases 3a, 3b, or 3c resolve, exactly **3 plans** are returned (`Cost-Optimal Plan`, `Waste-Optimal Plan`, and `Cost-Waste Balanced Plan`).

---

## 7. Minimum Feasible Budget ($B_{\text{min}}$) & Interval-Based Three-State Budget Feasibility Analysis

### 7.1 Mathematical Formulation & Data Separation
Let $\Omega$ be the candidate configuration search domain, and let $\Omega_{\text{feas}}$ be the subset of candidate configurations satisfying all mandatory constraints (headcount, venue capacity, dietary requirements, schedule boundaries) except the budget ceiling.

When mandatory cost items (e.g. custom venue hire, specialized equipment, unpriced catering tiers) lack verified prices across all resolution tiers, summing only the priced components produces a **lower bound of known expenditure (`known_cost_subtotal`)**, NOT an estimated minimum total event budget.

To prevent misrepresenting incomplete costs as total event budgets, the engine defines and separates four distinct fields in the optimization response:

1. **`known_cost_subtotal`** (`Decimal`):
   $$\text{known\_cost\_subtotal} = \min_{c \in \Omega_{\text{feas}}} \left( \sum_{i \in \text{Items}_{\text{priced}}(c)} \text{Cost}_i \right)$$
   The exact sum of all mandatory line items that possess confirmed or reference unit prices. Represents a deterministic mathematical lower bound for known expenditure.
2. **`unpriced_mandatory_dependencies`** (`List[str]`):
   Itemized list of mandatory line items required by candidate configurations in $\Omega_{\text{feas}}$ that remain unresolved (`unit_price is None`).
3. **`estimated_minimum_budget`** (`Decimal | None`):
   Total estimated minimum budget. This field is populated with a numeric value **only** if all unpriced mandatory dependencies can be defensibly estimated using documented benchmark estimation models with explicit provenance. If any mandatory item lacks a defensible estimation model, this field evaluates to `None` (unresolved).
4. **`minimum_budget_status`** (`MinimumBudgetStatus` enum):
   A qualified status code indicating the mathematical and data completeness of the budget calculation.

### 7.2 Qualified Budget Status Definitions

```text
+----------------------------------------------------------------------------------------------------+
|                                    MINIMUM BUDGET STATUS CODES (v3.4)                              |
+-------------------------------+--------------------------------------------------------------------+
| Status Code                   | Mathematical Condition & Data Completeness Guarantee               |
+-------------------------------+--------------------------------------------------------------------+
| PROVEN_MINIMUM_WITHIN_DOMAIN  | Domain Ω is fully defined and exhaustively evaluated; all mandatory|
|                               | line items have confirmed or reference prices. B_min is proven     |
|                               | the exact global minimum within domain Ω_feas.                     |
+-------------------------------+--------------------------------------------------------------------+
| BEST_KNOWN_FEASIBLE           | Domain Ω was sampled or truncated due to search complexity bounds; |
|                               | all evaluated line items are priced. B_min is the lowest feasible  |
|                               | cost found, but not mathematically proven to be global minimum.    |
+-------------------------------+--------------------------------------------------------------------+
| ESTIMATED_MINIMUM             | One or more mandatory cost items lack confirmed quotes, but ALL    |
|                               | missing prices were estimated using documented, defensible sources |
|                               | with explicit provenance and uncertainty bounds.                   |
+-------------------------------+--------------------------------------------------------------------+
| PARTIALLY_KNOWN_UNRESOLVED    | Mandatory line items remain unpriced and lack defensible benchmark |
|                               | models. `known_cost_subtotal` is reported as a known lower bound;  |
|                               | `estimated_minimum_budget` is None. Budget feasibility is UNKNOWN. |
+-------------------------------+--------------------------------------------------------------------+
| EXHAUSTIVE_SEARCH_NO_FEASIBLE | The search domain Ω was exhaustively evaluated and Ω_feas = ∅.     |
|                               | Proven that NO candidate configuration satisfies mandatory non-    |
|                               | budget constraints (e.g. venue capacity exceeded, dietary conflict)|
+-------------------------------+--------------------------------------------------------------------+
| INCOMPLETE_SEARCH_NO_FEASIBLE | Search was truncated, sampled, or aborted due to time/depth limits |
|                               | and no feasible configuration was discovered in the evaluated      |
|                               | subset. Infeasibility is NOT proven globally across domain Ω.      |
+-------------------------------+--------------------------------------------------------------------+
```

### 7.3 Interval-Based Three-State Budget Feasibility Model
To account for estimation uncertainty rigorously, the engine represents total mandatory event cost as an uncertainty interval $[B_{\text{lower}}, B_{\text{upper}}]$, where:
- $B_{\text{lower}}$: The defensible lower bound of total mandatory event cost (e.g. minimum reference procurement rate, or proven prices plus minimal plausible estimates for unquoted items).
- $B_{\text{point}}$: The defensible point estimate (e.g. median reference benchmark rate).
- $B_{\text{upper}}$: The defensible conservative upper bound (e.g. guaranteed contractual quote cap or high-water benchmark).
- $B_{\text{budget}}$: The organizer's allocated budget ceiling.
- When all mandatory items are verified quotes: $B_{\text{lower}} = B_{\text{point}} = B_{\text{upper}} = B_{\text{exact}}$.
- When mandatory items remain unpriced without defensible estimation intervals: $B_{\text{lower}} = \text{known\_cost\_subtotal}$ and $B_{\text{upper}} = \infty$.

```text
+----------------------------------------------------------------------------------------------------+
|                         INTERVAL-BASED THREE-STATE BUDGET FEASIBILITY MODEL                        |
+-----------------------+----------------------------------------------------------------------------+
| Feasibility Status    | Mathematical Condition & Uncertainty Guarantee                             |
+-----------------------+----------------------------------------------------------------------------+
| FEASIBLE              | All mandatory costs are resolved or have defensible bounded estimates, and|
|                       | the verified total or defensible conservative upper bound is within budget:|
|                       |                            B_upper <= B_budget                             |
+-----------------------+----------------------------------------------------------------------------+
| INFEASIBLE            | The defensible lower bound alone exceeds the budget:                       |
|                       |                            B_lower > B_budget                              |
|                       | Even under the most optimistic pricing realization, budget is exceeded.    |
+-----------------------+----------------------------------------------------------------------------+
| UNKNOWN               | Feasibility cannot be established mathematically from available evidence:  |
|                       | (1) Uncertainty interval straddles budget: B_lower <= B_budget < B_upper;  |
|                       | (2) Mandatory prices are unpriced (PARTIALLY_KNOWN_UNRESOLVED); OR         |
|                       | (3) Estimation interval is unavailable, unhedged, or insufficiently        |
|                       |     defensible.                                                            |
+-----------------------+----------------------------------------------------------------------------+
```

#### Core Invariants on Feasibility & Point Estimates:
1. **Point Estimate Invariant**: A point estimate exceeding the budget ($B_{\text{point}} > B_{\text{budget}}$) **must NOT independently establish `INFEASIBLE`**. If $B_{\text{lower}} \le B_{\text{budget}}$, a plausible pricing realization exists within budget; therefore, status evaluates strictly to `UNKNOWN`.
2. **Strict Infeasible Condition**: `INFEASIBLE` is returned **only** when $B_{\text{lower}} > B_{\text{budget}}$.
3. **Strict Feasible Condition**: `FEASIBLE` is returned **only** when $B_{\text{upper}} \le B_{\text{budget}}$, requiring that the upper bound be justified as a true conservative bound.

### 7.4 Statistical Percentiles vs. Guaranteed Upper Bounds
When pricing estimation models utilize empirical statistical distributions (e.g., historical procurement databases):

1. **Statistical Nature of Percentiles**: A 95th-percentile estimate (or any quantile $\hat{B}_p$) is an empirical statistical confidence bound ($P(B \le \hat{B}_p) = 0.95$), **not an absolute maximum or guaranteed upper bound**. By definition, there remains a 5% tail probability that actual expenditure exceeds $\hat{B}_{95\%}$.
2. **Prohibition of Calling Statistical Estimates Guaranteed**: The system **must never call budget feasibility mathematically guaranteed** when based on statistical percentiles.
3. **Explicit Confidence Disclosure & Separation**: If a statistical percentile (e.g. 95th percentile) is used to size $B_{\text{upper}}$:
   - The system **must report the confidence level explicitly** in the API payload:
     ```json
     {
       "budget_feasibility": "UNKNOWN",
       "known_cost_subtotal": 14000.00,
       "probabilistic_budget_assessment": {
         "confidence_level": 0.95,
         "percentile_upper_bound": 19500.00,
         "budget_ceiling": 20000.00,
         "probability_within_budget": 0.95,
         "interpretation": "95% statistical confidence that total costs remain within budget; unquoted items subject to market tail risk."
       }
     }
     ```
   - The formal `budget_feasibility` remains `UNKNOWN` (unless a hard contractual cap guarantees $B_{\text{upper}} \le B_{\text{budget}}$).
   - The probabilistic budget assessment is presented **separately** from confirmed `FEASIBLE` status.
4. **No Silent Upgrades**: The engine **never silently treats a statistical percentile as a hard upper bound**.
5. **FEASIBLE Requirement**: Only when the available evidence justifies a true guaranteed bound (e.g., binding vendor quote ceiling, fixed catalog contract) does $B_{\text{upper}} \le B_{\text{budget}}$ produce confirmed `FEASIBLE`.

#### Frontend Representation & UI Guidance:
- `FEASIBLE`: Green badge `"Within Budget"` (guaranteed by confirmed quotes or contractual caps).
- `INFEASIBLE`: Red badge `"Over Budget (Deficit: ₹X)"` (proven deficit where even $B_{\text{lower}} > B_{\text{budget}}$).
- `UNKNOWN`: Amber/neutral badge `"Budget Status: Unconfirmed"` with itemized disclosure:
  - If statistical bound exists: *"95% Estimated Confidence within Budget (Unquoted items: Venue Hall A, AV Package). Formal quote required to guarantee feasibility."*
  - If unpriced items lack bounds: *"Budget Unconfirmed (Unpriced items: Venue Hall A). Known subtotal: ₹14,000.00."*
- Unresolved plans are **never displayed as over-budget**.

---

## 8. Technology Evaluation: Pure Python vs. OR-Tools

```text
+----------------------------------------------------------------------------------------------------+
|                                    TECHNOLOGY TRADEOFF EVALUATION                                  |
+-------------------------------+----------------------------------+---------------------------------+
| Architectural Dimension       | Pure Python + Exact Pareto Sort  | Google OR-Tools (CP-SAT / SCIP) |
+-------------------------------+----------------------------------+---------------------------------+
| Problem Formulation           | Discrete Combinatorial Cascade   | Mixed Integer Linear / CP       |
| Arithmetic Consistency        | 100% REUSE of CostCalculator,    | 0% REUSE. Requires duplicating  |
|                               | FoodCalculator, WasteCalculator  | tax tiers and pricing in solver |
| Code Duplication Risk         | ZERO. Single source of truth.    | HIGH. Divergent formulas risk.  |
| Missing-Data Handling         | Native None propagation & 3-state| Requires arbitrary numerical    |
|                               | semantics directly supported.    | imputations or complex penalty M|
| Dependency & Binary Burden    | ZERO external dependencies.      | Adds 50-100MB compiled binaries |
| Performance Target            | Target < 100 ms for N <= 216     | 150-500 ms initialization lag   |
+-------------------------------+----------------------------------+---------------------------------+
```

**Architectural Decision**: **Pure Python with Exact Non-Dominated Pareto Filtering**.  
Directly calling the validated domain calculators ensures 100% calculation consistency, avoids re-implementing tax and pricing rules in an external solver, natively supports `None` missing-data propagation, and eliminates external C++ binary dependencies.

---

## 9. Performance Benchmark Methodology

All execution performance numbers are **design targets**, not pre-measured claims. Prior to milestone completion, the implementation will be benchmarked under this strict protocol:

### 9.1 Benchmark Protocol Specification
- **Hardware & Environment**: Python 3.12, Windows 11 / Linux x86_64, standard 4-core developer environment.
- **Warm-Up & Repetitions**: 10 untimed warm-up runs followed by 50 timed iterations. Reports Minimum, Median, P95, and Maximum latency.
- **Component Instrumentation**:
  1. $\tau_{\text{gen}}$: Candidate generation latency.
  2. $\tau_{\text{eval}}$: Domain evaluation cascade latency (Food + Waste + Cost + Constraints).
  3. $\tau_{\text{pareto}}$: Non-dominated Pareto sorting latency.
  4. $\tau_{\text{total}}$: End-to-end pipeline latency.

### 9.2 Benchmark Test Scenarios
1. **Scenario A (Small Workshop)**: 50 attendees, 1 day, 1 meal, 2 packaging items ($\|\Omega\| = 24$). Target $\tau_{\text{total}} < 25\text{ ms}$.
2. **Scenario B (Standard Fest)**: 250 attendees, 1 day, 2 meals, 4 packaging items, 2 plastic items ($\|\Omega\| = 72$). Target $\tau_{\text{total}} < 60\text{ ms}$.
3. **Scenario C (Worst-Case Multi-Day Symposium)**: 1,000 attendees, 3 days, 6 meals, full packaging catalog, custom cost items, station options ($\|\Omega\| = 216$). Target $\tau_{\text{total}} < 150\text{ ms}$.

---

## 10. Reusable Architecture & System Integration

### 10.1 Preserved Three-Phase Execution Workflow
The optimizer seamlessly integrates with the approved 3-phase execution architecture:
1. **Pre-Event Phase**: Wizard inputs, whole-event candidate optimization (`POST /api/v1/planning/generate`), plan selection, and preparation checklists.
2. **During-Event Phase**: Execution timetable generated by `SchedulingEngine`, operational resource manifest, and volunteer station guidelines.
3. **Post-Event Phase**: Teardown tasks, dishwashing return confirmation, and post-event waste audit reporting.

### 10.2 Database Safety Invariants
- **Zero Schema Migrations**: The existing PostgreSQL schema (`events`, `budgets`, `cost_items`, `plans`, `constraints`, `assumptions`, `reference_prices`) supports all Milestone 3.2 data requirements.
- **Stateless Optimization**: Candidate generation and Pareto sorting run purely in memory over validated request snapshots. The database is updated **only** when an organizer explicitly confirms plan selection via `POST /api/v1/planning/plans/select`.
- **Focused Environmental Scope**: Engine scope is strictly focused on physical waste reduction, food-waste reduction, reusable tableware allocation, and procurement cost optimization. No excluded or unmeasured metrics are introduced.

---

## 11. Acceptance Test Suite Matrix

```text
+----------------------------------------------------------------------------------------------------+
|                                    ACCEPTANCE TEST SUITE MATRIX                                    |
+----+------------------------------+----------------------------------------------------------------+
| #  | Test Case                    | Verification Target & Invariant Assertion                      |
+----+------------------------------+----------------------------------------------------------------+
| 1  | Unpriced Item Handling       | Unpriced mandatory cost marks candidate PARTIAL; never ₹0.     |
| 2  | Known Cost Subtotal          | Summing priced items yields known_cost_subtotal lower bound.   |
| 3  | Uncertainty Straddles Budget | B_lower <= Budget < B_upper evaluates to UNKNOWN, not FEASIBLE.|
| 4  | Point Estimate Over Budget   | B_lower <= Budget < B_point evaluates to UNKNOWN, not INFEAS.  |
| 5  | Strict Infeasible Definition | B_lower > Budget evaluates to INFEASIBLE.                      |
| 6  | True Upper Bound Feasible    | Guaranteed B_upper <= Budget evaluates to FEASIBLE.            |
| 7  | Statistical Percentile Disc. | 95th percentile reported as probabilistic disclosure; UNKNOWN. |
| 8  | Waste Missing Semantics      | Unconfigured waste stream yields None; never coerced to 0 kg.  |
| 9  | Single-Use Independence      | Z_single_use is never substituted for Z_waste_mass in distance.|
| 10 | Dietary Mandate Protection   | Required Vegetarian produces exactly 0 non-veg portions.       |
| 11 | Confirmed Price Authority    | Vendor quotation price is never overridden by reference price. |
| 12 | Missing Assumption Integrity | Missing assumption logged in missing_assumptions; no guessing. |
| 13 | Duplicate Candidate Pruning  | Identical configuration vectors pruned before evaluation.      |
| 14 | Incomplete Pareto Dominance  | Candidate with missing objective cannot dominate or be domin-  |
|    |                              | ated on that dimension.                                        |
| 15 | Cost-Waste Balanced Plan Sel | Balanced alternative uses distance to (0,0) in 2-D subspace.   |
| 16 | Degenerate Range Handling    | Selects median along varying objective when one range is zero; |
|    |                              | does not manufacture balanced plan if both ranges are zero.    |
| 17 | Dynamic Plan Count Sizing    | Returns 1 or 2 plans when <= 2 distinct alternatives exist.    |
| 18 | Infeasibility Qualification  | EXHAUSTIVE_SEARCH_NO_FEASIBLE vs INCOMPLETE_SEARCH_NO_FEASIBLE.|
| 19 | Dietary Fallback Disclosure  | 0.70 ratio is disclosed with organizer override enabled.       |
| 20 | Wizard State Immutability    | Original wizard configuration snapshot is never mutated.       |
+----+------------------------------+----------------------------------------------------------------+
```

---

## 12. Remaining Limitations & Risks

1. **Unpriced Custom Organizer Items**:
   - *Limitation*: When organizers enter custom line items without providing unit quotes.
   - *Handling*: Handled deterministically by setting status to `PARTIALLY_KNOWN_UNRESOLVED`, itemizing unpriced items in `unpriced_mandatory_dependencies`, reporting `known_cost_subtotal`, and assigning feasibility status `BudgetFeasibilityStatus.UNKNOWN`.
2. **Multi-Day Attendee Fluctuation**:
   - *Limitation*: Sizing attendance dynamically per individual day (e.g. 100 on Day 1, 300 on Day 2).
   - *Handling*: Milestone 3.2 models peak/expected attendees across duration; per-session granular tracking is formally scheduled for Phase 3.4.

---

## 13. Final Verdict

# **READY FOR DESIGN APPROVAL**

All v3.4 review clarifications have been completely incorporated:
- Interval-based feasibility reasoning $[B_{\text{lower}}, B_{\text{upper}}]$ formalized: `INFEASIBLE` strictly requires $B_{\text{lower}} > B_{\text{budget}}$; point estimates exceeding budget independently evaluate to `UNKNOWN`.
- Statistical confidence bounds (e.g., 95th percentile) are strictly distinguished from guaranteed bounds, reported with explicit confidence disclosures, and never silently treated as hard upper bounds.
- Cost-Waste Balanced Plan uses strictly and exclusively two dimensions ($Z_{\text{cost}}$ in INR and $Z_{\text{waste\_mass}}$ in kg); $Z_{\text{single\_use}}$ remains strictly independent.
- Missing metrics and degenerate ranges are formally defined; tie-breaking cascade is deterministic.
- Pure software-only implementation, zero schema migrations, and zero excluded environmental metrics preserved.

Awaiting user authorization to proceed to Phase 3.2 implementation.
