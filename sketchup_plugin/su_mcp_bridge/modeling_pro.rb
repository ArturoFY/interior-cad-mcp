# frozen_string_literal: true

module InteriorCadMcp
  # Advanced Interior 3D Modeling Pro commands (v0.8.0) for SketchUp 2025:
  #   - Follow-Me architectural profiles (baseboards, crown moldings, LED coves, custom 2D profiles)
  #   - Solid Boolean operations (union/subtract/intersect) + recessed architectural wall niches
  #   - Non-destructive editing inside existing groups/components (list children, add shelves/dividers, resize, recolor)
  #   - Native SketchUp SectionPlane management
  #   - Automated 3D collision, floating-object, and ergonomic walkway (< 0.80 m) auditor
  module ModelingPro
    PROFILE_PRESETS_M = {
      'baseboard' => [[0.0, 0.0], [0.015, 0.0], [0.015, 0.088], [0.008, 0.10], [0.0, 0.10]],
      'zocalo' => [[0.0, 0.0], [0.015, 0.0], [0.015, 0.088], [0.008, 0.10], [0.0, 0.10]],
      'crown_molding' => [[0.0, 0.0], [0.08, 0.0], [0.08, -0.02], [0.055, -0.035], [0.035, -0.06], [0.015, -0.08], [0.0, -0.08]],
      'cornisa' => [[0.0, 0.0], [0.08, 0.0], [0.08, -0.02], [0.055, -0.035], [0.035, -0.06], [0.015, -0.08], [0.0, -0.08]],
      'led_cove' => [[0.0, 0.0], [0.14, 0.0], [0.14, 0.055], [0.125, 0.055], [0.125, 0.015], [0.015, 0.015], [0.015, 0.15], [0.0, 0.15]],
      'foseado_led' => [[0.0, 0.0], [0.14, 0.0], [0.14, 0.055], [0.125, 0.055], [0.125, 0.015], [0.015, 0.015], [0.015, 0.15], [0.0, 0.15]],
      'countertop_bullnose' => [[0.0, 0.0], [0.60, 0.0], [0.60, 0.032], [0.59, 0.04], [0.0, 0.04]],
      'encimera' => [[0.0, 0.0], [0.60, 0.0], [0.60, 0.032], [0.59, 0.04], [0.0, 0.04]],
      'slat' => [[0.0, 0.0], [0.03, 0.0], [0.03, 0.025], [0.0, 0.025]],
      'liston' => [[0.0, 0.0], [0.03, 0.0], [0.03, 0.025], [0.0, 0.025]]
    }.freeze

    WALL_MOUNT_KEYWORDS = %w[
      TV PANTALLA CUADRO ESPEJO REPISA LAMPARA PENDANT COLGANTE APLIQUE
      CORTINA PERSIANA RELOJ FOSEADO CORNISA MOLDURA TECHO CIELO AIRE AC
    ].freeze

    RUG_OR_MAT_KEYWORDS = %w[ALFOMBRA TAPETE RUG MAT PISO ZOCALO RODAPIE].freeze

    def assign_tag(ent, tag_name)
      lyr = ensure_tag(tag_name)
      ent.layer = lyr if lyr
    end

    def apply_hex_color(ent, color_hex)
      return if color_hex.nil? || color_hex.to_s.strip.empty?

      clean = color_hex.to_s.strip.delete_prefix('#').upcase
      mat_name = "MCP_#{clean}"
      mat = model.materials[mat_name] || model.materials.add(mat_name)
      mat.color = hex_to_color(clean)
      ent.material = mat
    end

    def cmd_create_profile_extrusion(params)
      name = (params['name'] || 'Perfil_FollowMe').to_s
      path_raw = params.fetch('path_points_m')
      raise ArgumentError, 'path_points_m must contain at least 2 [x,y,z] points' unless path_raw.is_a?(Array) && path_raw.length >= 2

      closed_loop = !!params['closed_loop']
      preset = params['profile_preset'].to_s.downcase.strip
      profile_2d = params['profile_2d_m']
      if (!profile_2d || !profile_2d.is_a?(Array) || profile_2d.length < 3) && !preset.empty?
        profile_2d = PROFILE_PRESETS_M[preset]
        raise ArgumentError, "Unknown profile_preset '#{preset}'. Valid: #{PROFILE_PRESETS_M.keys.join(', ')}" unless profile_2d
      end
      raise ArgumentError, 'Provide either profile_preset or profile_2d_m (>= 3 [u, v] points)' unless profile_2d.is_a?(Array) && profile_2d.length >= 3

      scale_u = (params['width_scale'] || 1.0).to_f
      scale_v = (params['height_scale'] || 1.0).to_f
      tag_name = (params['tag'] || '03_CARPINTERIA').to_s
      color_hex = params['color_hex']

      pts3d = path_raw.map do |p|
        Geom::Point3d.new(p[0].to_f.m, p[1].to_f.m, (p[2] || 0.0).to_f.m)
      end
      pts3d << pts3d.first if closed_loop && pts3d.first.distance(pts3d.last) > 0.001.m

      # Compute local orthonormal basis at start segment: tangent T, up V, side U
      t_vec = pts3d[1] - pts3d[0]
      raise ArgumentError, 'First two path_points_m cannot be identical' if t_vec.length < 1e-6

      t_vec.normalize!
      up_ref = t_vec.parallel?(Z_AXIS) ? Y_AXIS : Z_AXIS
      u_vec = t_vec.cross(up_ref)
      u_vec.normalize!
      v_vec = u_vec.cross(t_vec)
      v_vec.normalize!

      grp = model.active_entities.add_group
      grp.name = name
      assign_tag(grp, tag_name)

      # Build path edges first
      path_edges = grp.entities.add_curve(pts3d)
      raise 'Failed to create Follow-Me path curve' unless path_edges && !path_edges.empty?

      # Build profile face perpendicular to start tangent at pts3d[0]
      origin = pts3d[0]
      prof_pts = profile_2d.map do |uv|
        u_m = uv[0].to_f * scale_u
        v_m = uv[1].to_f * scale_v
        pt = origin.offset(u_vec, u_m.m)
        pt.offset(v_vec, v_m.m)
      end

      face = grp.entities.add_face(prof_pts)
      raise 'Failed to create Follow-Me profile face (check non-collinear profile points)' unless face

      ok = face.followme(path_edges)
      raise 'SketchUp Follow-Me failed along given path' unless ok

      # Clean leftover unattached guide path edges if open
      path_edges.each { |e| e.erase! if e.valid? && e.faces.empty? }
      apply_hex_color(grp, color_hex) if color_hex && !color_hex.to_s.empty?

      {
        name: grp.name,
        persistent_id: grp.persistent_id,
        tag: tag_name,
        profile_preset: preset.empty? ? 'custom' : preset,
        path_points: pts3d.length,
        closed_loop: closed_loop,
        bounds_m: bbox_to_hash(grp.bounds)
      }
    end

    def cmd_solid_boolean_or_niche(params)
      op = (params['operation'] || 'recessed_niche').to_s.downcase.strip
      target_name = params.fetch('target_name').to_s
      target = find_entity_by_name_or_id(target_name)
      raise ArgumentError, "Target entity not found: #{target_name}" unless target

      if %w[union subtract intersect].include?(op)
        tool_name = params.fetch('tool_name').to_s
        tool_ent = find_entity_by_name_or_id(tool_name)
        raise ArgumentError, "Tool entity not found: #{tool_name}" unless tool_ent
        raise ArgumentError, "Target '#{target_name}' is not a watertight Solid (manifold? == false)" unless target.respond_to?(:manifold?) && target.manifold?
        raise ArgumentError, "Tool '#{tool_name}' is not a watertight Solid (manifold? == false)" unless tool_ent.respond_to?(:manifold?) && tool_ent.manifold?

        result_ent = case op
                     when 'union' then target.union(tool_ent)
                     when 'subtract' then tool_ent.subtract(target)
                     when 'intersect' then target.intersect(tool_ent)
                     end
        raise "Solid #{op} failed between '#{target_name}' and '#{tool_name}'" unless result_ent

        result_ent.name = (params['result_name'] || target_name).to_s
        return {
          operation: op,
          result_name: result_ent.name,
          persistent_id: result_ent.persistent_id,
          manifold: result_ent.respond_to?(:manifold?) ? result_ent.manifold? : nil,
          bounds_m: bbox_to_hash(result_ent.bounds)
        }
      end

      if op == 'recessed_niche'
        offset_m = (params['offset_m'] || 0.5).to_f
        width_m = (params['width_m'] || 0.80).to_f
        height_m = (params['height_m'] || 0.45).to_f
        sill_m = (params['sill_m'] || 1.10).to_f
        depth_m = (params['depth_m'] || 0.10).to_f
        side = (params['side'] || 'front').to_s.downcase

        bb = target.bounds
        w_x = to_m(bb.width)
        w_y = to_m(bb.depth)
        x_min = to_m(bb.min.x)
        y_min = to_m(bb.min.y)
        z_min = to_m(bb.min.z)

        # Build solid cutter box protruding 0.04 m from selected wall face so boolean subtract leaves a clean recess
        cutter = model.active_entities.add_group
        cutter.name = '__niche_cutter_tmp'
        if w_x >= w_y
          cx0 = x_min + offset_m
          cx1 = cx0 + width_m
          cy0 = side == 'back' ? (y_min + w_y - depth_m) : (y_min - 0.04)
          cy1 = side == 'back' ? (y_min + w_y + 0.04) : (y_min + depth_m)
        else
          cy0 = y_min + offset_m
          cy1 = cy0 + width_m
          cx0 = side == 'back' ? (x_min + w_x - depth_m) : (x_min - 0.04)
          cx1 = side == 'back' ? (x_min + w_x + 0.04) : (x_min + depth_m)
        end
        cz0 = z_min + sill_m
        f = cutter.entities.add_face(
          [cx0.m, cy0.m, cz0.m],
          [cx1.m, cy0.m, cz0.m],
          [cx1.m, cy1.m, cz0.m],
          [cx0.m, cy1.m, cz0.m]
        )
        f.reverse! if f.normal.z < 0
        f.pushpull(height_m.m)

        if target.respond_to?(:manifold?) && target.manifold? && cutter.manifold?
          res_wall = cutter.subtract(target)
          raise 'Solid subtract failed while carving recessed niche' unless res_wall

          res_wall.name = target_name
          return {
            operation: 'recessed_niche',
            method: 'solid_boolean_subtract',
            target_name: res_wall.name,
            persistent_id: res_wall.persistent_id,
            niche_m: { offset: offset_m, width: width_m, height: height_m, sill: sill_m, depth: depth_m },
            bounds_m: bbox_to_hash(res_wall.bounds)
          }
        else
          # Non-manifold wall fallback: keep cutter as a recessed niche lining box on 03_CARPINTERIA
          cutter.name = (params['result_name'] || "Nicho_#{target_name}").to_s
          assign_tag(cutter, '03_CARPINTERIA')
          apply_hex_color(cutter, params['color_hex'] || '#D8C7B2')
          return {
            operation: 'recessed_niche',
            method: 'niche_box_fallback_non_manifold',
            target_name: target_name,
            niche_group: cutter.name,
            bounds_m: bbox_to_hash(cutter.bounds)
          }
        end
      end

      raise ArgumentError, "Unknown operation '#{op}'. Supported: union, subtract, intersect, recessed_niche"
    end

    def cmd_edit_group_interior(params)
      entity_name = params.fetch('entity_name').to_s
      action = (params['action'] || 'list_children').to_s.downcase.strip
      ent = find_entity_by_name_or_id(entity_name)
      raise ArgumentError, "Entity not found: #{entity_name}" unless ent

      ents = ent.respond_to?(:entities) ? ent.entities : ent.definition.entities

      case action
      when 'list_children'
        children = ents.grep(Sketchup::Group).concat(ents.grep(Sketchup::ComponentInstance)).map do |ch|
          {
            name: ch.name.empty? ? "(unnamed_#{ch.persistent_id})" : ch.name,
            persistent_id: ch.persistent_id,
            type: ch.is_a?(Sketchup::Group) ? 'group' : 'component',
            local_bounds_m: bbox_to_hash(ch.bounds)
          }
        end
        { entity: ent.name, children_count: children.length, children: children, world_bounds_m: bbox_to_hash(ent.bounds) }

      when 'add_shelf'
        z_local = (params['z_local_m'] || 0.40).to_f
        thick = (params['thickness_m'] || 0.018).to_f
        inset = (params['inset_m'] || 0.018).to_f
        bb = ent.definition.bounds
        x0 = bb.min.x + inset.m
        x1 = bb.max.x - inset.m
        y0 = bb.min.y + inset.m
        y1 = bb.max.y - inset.m
        raise ArgumentError, 'Group is too small for requested shelf inset' if x1 <= x0 || y1 <= y0

        shelf_grp = ents.add_group
        shelf_grp.name = (params['child_name'] || "Repisa_z#{z_local.round(2)}").to_s
        z0 = bb.min.z + z_local.m
        f = shelf_grp.entities.add_face([x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0])
        f.reverse! if f.normal.z < 0
        f.pushpull(thick.m)
        apply_hex_color(shelf_grp, params['color_hex']) if params['color_hex']
        { entity: ent.name, action: 'add_shelf', child_name: shelf_grp.name, z_local_m: z_local, thickness_m: thick }

      when 'add_vertical_divider'
        x_local = (params['x_local_m'] || 0.45).to_f
        thick = (params['thickness_m'] || 0.018).to_f
        inset = (params['inset_m'] || 0.018).to_f
        bb = ent.definition.bounds
        x0 = bb.min.x + x_local.m - (thick / 2.0).m
        x1 = x0 + thick.m
        y0 = bb.min.y + inset.m
        y1 = bb.max.y - inset.m
        z0 = bb.min.z + inset.m
        z1 = bb.max.z - inset.m
        raise ArgumentError, 'Group is too small for vertical divider' if y1 <= y0 || z1 <= z0

        div_grp = ents.add_group
        div_grp.name = (params['child_name'] || "Division_x#{x_local.round(2)}").to_s
        f = div_grp.entities.add_face([x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0])
        f.reverse! if f.normal.z < 0
        f.pushpull(z1 - z0)
        apply_hex_color(div_grp, params['color_hex']) if params['color_hex']
        { entity: ent.name, action: 'add_vertical_divider', child_name: div_grp.name, x_local_m: x_local, thickness_m: thick }

      when 'resize_bounds'
        bb = ent.bounds
        cur_w = [to_m(bb.width), 0.001].max
        cur_d = [to_m(bb.depth), 0.001].max
        cur_h = [to_m(bb.height), 0.001].max
        sx = params['target_width_m'] ? (params['target_width_m'].to_f / cur_w) : 1.0
        sy = params['target_depth_m'] ? (params['target_depth_m'].to_f / cur_d) : 1.0
        sz = params['target_height_m'] ? (params['target_height_m'].to_f / cur_h) : 1.0
        anchor = bb.min
        tr = Geom::Transformation.scaling(anchor, sx, sy, sz)
        ent.transform!(tr)
        { entity: ent.name, action: 'resize_bounds', scale_applied: [sx.round(4), sy.round(4), sz.round(4)], new_bounds_m: bbox_to_hash(ent.bounds) }

      when 'recolor_child'
        child_name = params.fetch('child_name').to_s
        color_hex = params.fetch('color_hex').to_s
        target_child = ents.find { |c| c.respond_to?(:name) && (c.name.casecmp?(child_name) || c.persistent_id.to_s == child_name) }
        raise ArgumentError, "Child '#{child_name}' not found inside '#{entity_name}'" unless target_child

        apply_hex_color(target_child, color_hex)
        { entity: ent.name, action: 'recolor_child', child_name: target_child.name, color_hex: color_hex }

      else
        raise ArgumentError, "Unknown edit_group_interior action '#{action}'. Valid: list_children, add_shelf, add_vertical_divider, resize_bounds, recolor_child"
      end
    end

    def cmd_manage_section_plane(params)
      action = (params['action'] || 'create').to_s.downcase.strip
      case action
      when 'list'
        planes = model.active_entities.grep(Sketchup::SectionPlane).map do |sp|
          {
            name: sp.respond_to?(:name) ? sp.name : '',
            symbol: sp.respond_to?(:symbol) ? sp.symbol : '',
            active: sp.active?,
            plane: sp.get_plane.map { |v| v.round(4) },
            persistent_id: sp.persistent_id
          }
        end
        { count: planes.length, section_planes: planes }

      when 'create'
        name = (params['name'] || 'Corte_AA').to_s
        symbol = (params['symbol'] || 'A').to_s[0..2]
        orient = (params['orientation'] || 'horizontal').to_s.downcase
        coord = (params['coord_m'] || 1.5).to_f
        flip = !!params['flip']
        activate = params.key?('activate') ? !!params['activate'] : true

        sign = flip ? -1.0 : 1.0
        plane = case orient
                when 'plan', 'z'
                  [Geom::Point3d.new(0, 0, coord.m), Geom::Vector3d.new(0, 0, -sign)]
                when 'vertical_x', 'vertical', 'x'
                  [Geom::Point3d.new(coord.m, 0, 0), Geom::Vector3d.new(sign, 0, 0)]
                else # 'horizontal', 'y'
                  [Geom::Point3d.new(0, coord.m, 0), Geom::Vector3d.new(0, sign, 0)]
                end

        sp = model.active_entities.add_section_plane(plane)
        sp.name = name if sp.respond_to?(:name=)
        sp.symbol = symbol if sp.respond_to?(:symbol=)
        sp.activate if activate
        model.rendering_options['DisplaySectionPlanes'] = true if params['show_plane_symbol']
        model.rendering_options['DisplaySectionCuts'] = true
        { action: 'create', name: name, symbol: symbol, orientation: orient, coord_m: coord, active: sp.active?, persistent_id: sp.persistent_id }

      when 'activate'
        target = params.fetch('name').to_s
        sp = model.active_entities.grep(Sketchup::SectionPlane).find { |s| (s.respond_to?(:name) && s.name.casecmp?(target)) || s.persistent_id.to_s == target }
        raise ArgumentError, "SectionPlane not found: #{target}" unless sp

        sp.activate
        model.rendering_options['DisplaySectionCuts'] = true
        { action: 'activate', name: sp.name, active: sp.active? }

      when 'delete'
        target = params['name'].to_s
        planes = model.active_entities.grep(Sketchup::SectionPlane)
        removed = 0
        planes.each do |sp|
          next unless target.empty? || (sp.respond_to?(:name) && sp.name.casecmp?(target)) || sp.persistent_id.to_s == target

          sp.erase!
          removed += 1
        end
        { action: 'delete', removed: removed }

      else
        raise ArgumentError, "Unknown section_plane action '#{action}'. Valid: create, list, activate, delete"
      end
    end

    def cmd_audit_ergonomics_collisions(params)
      min_walkway_m = (params['min_walkway_m'] || 0.80).to_f
      ignore_tags = (params['ignore_tags'] || %w[01_ARQ_PISO 01_ARQ_TECHO 05_ARQ_COTAS]).map(&:upcase)

      items = []
      model.active_entities.each do |ent|
        next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
        next if ent.hidden?

        tag_name = ent.layer ? ent.layer.name.to_s : 'Untagged'
        next if ignore_tags.include?(tag_name.upcase)

        bb = ent.bounds
        next if bb.empty?

        items << {
          name: ent.name.empty? ? "(unnamed_#{ent.persistent_id})" : ent.name,
          tag: tag_name,
          is_wall: tag_name.upcase.include?('MURO') || ent.name.upcase.include?('MURO'),
          min_x: to_m(bb.min.x),
          max_x: to_m(bb.max.x),
          min_y: to_m(bb.min.y),
          max_y: to_m(bb.max.y),
          min_z: to_m(bb.min.z),
          max_z: to_m(bb.max.z)
        }
      end

      collisions = []
      tight_clearances = []
      floating_items = []

      # 1. Floating furniture check
      items.each do |it|
        next if it[:is_wall]

        name_up = it[:name].upcase
        next if WALL_MOUNT_KEYWORDS.any? { |kw| name_up.include?(kw) }
        next if it[:tag].upcase.include?('ILUM')

        if it[:min_z] > 0.03
          # Check if resting on top of another item
          supported = items.any? do |other|
            next false if other.equal?(it)

            ov_x = [it[:max_x], other[:max_x]].min - [it[:min_x], other[:min_x]].max
            ov_y = [it[:max_y], other[:max_y]].min - [it[:min_y], other[:min_y]].max
            ov_x > 0.05 && ov_y > 0.05 && (it[:min_z] - other[:max_z]).abs <= 0.03
          end
          unless supported
            floating_items << { name: it[:name], min_z_m: it[:min_z].round(3), note: 'Floating above floor with no supporting furniture underneath.' }
          end
        end
      end

      # 2. Pairwise 3D AABB collision & tight ergonomic walkway check
      n = items.length
      (0...n).each do |i|
        a = items[i]
        ((i + 1)...n).each do |j|
          b = items[j]
          next if a[:is_wall] && b[:is_wall]

          a_rug = RUG_OR_MAT_KEYWORDS.any? { |kw| a[:name].upcase.include?(kw) }
          b_rug = RUG_OR_MAT_KEYWORDS.any? { |kw| b[:name].upcase.include?(kw) }
          next if a_rug || b_rug

          ov_x = [a[:max_x], b[:max_x]].min - [a[:min_x], b[:min_x]].max
          ov_y = [a[:max_y], b[:max_y]].min - [a[:min_y], b[:min_y]].max
          ov_z = [a[:max_z], b[:max_z]].min - [a[:min_z], b[:min_z]].max

          # Real 3D interpenetration (> 3 cm in all 3 axes)
          if ov_x > 0.03 && ov_y > 0.03 && ov_z > 0.03
            collisions << {
              entity_a: a[:name],
              entity_b: b[:name],
              overlap_m: [ov_x.round(3), ov_y.round(3), ov_z.round(3)]
            }
          elsif !a[:is_wall] && !b[:is_wall] && ov_z > 0.15
            # Horizontal gap between two loose/built-in pieces that face each other
            gap_x = ov_x < 0 ? -ov_x : 0.0
            gap_y = ov_y < 0 ? -ov_y : 0.0
            facing_x = ov_y > 0.35 && gap_x > 0.12 && gap_x < min_walkway_m
            facing_y = ov_x > 0.35 && gap_y > 0.12 && gap_y < min_walkway_m
            if facing_x || facing_y
              gap_val = facing_x ? gap_x : gap_y
              # Ignore intentional coffee-table-to-sofa 0.35..0.55 m ergonomic reach zone
              pair_names = "#{a[:name]} #{b[:name]}".upcase
              is_coffee_sofa = pair_names.include?('SOFA') && (pair_names.include?('CENTRO') || pair_names.include?('COFFEE'))
              is_chair_desk = (pair_names.include?('SILLA') || pair_names.include?('CHAIR')) && (pair_names.include?('ESCRITORIO') || pair_names.include?('MESA') || pair_names.include?('DESK'))
              next if is_coffee_sofa || is_chair_desk

              tight_clearances << {
                entity_a: a[:name],
                entity_b: b[:name],
                clearance_m: gap_val.round(3),
                recommended_min_m: min_walkway_m
              }
            end
          end
        end
      end

      feng_shui_report = nil
      if params.key?('audit_feng_shui') ? !!params['audit_feng_shui'] : true
        fs_findings = []
        fs_recs = []
        walls = items.select { |it| it[:is_wall] }
        doors = items.select { |it| it[:name].upcase.match?(/PUERTA|DOOR/) || it[:tag].upcase.include?('VANO') }
        beds = items.select { |it| it[:name].upcase.match?(/CAMA|BED|LITERA|CAMAROTE/) }
        desks = items.select { |it| it[:name].upcase.match?(/ESCRITORIO|DESK|GAMER|BATTLESTATION/) }
        mirrors = items.select { |it| it[:name].upcase.match?(/ESPEJO|MIRROR/) }

        # 1. Solid wall backing check for beds and desks (Posición de Mando)
        (beds + desks).each do |anchor|
          backed = walls.any? do |w|
            near_x = (anchor[:min_x] - w[:max_x]).abs < 0.25 || (w[:min_x] - anchor[:max_x]).abs < 0.25
            near_y = (anchor[:min_y] - w[:max_y]).abs < 0.25 || (w[:min_y] - anchor[:max_y]).abs < 0.25
            ov_x = [anchor[:max_x], w[:max_x]].min - [anchor[:min_x], w[:min_x]].max
            ov_y = [anchor[:max_y], w[:max_y]].min - [anchor[:min_y], w[:min_y]].max
            (near_x && ov_y > 0.45) || (near_y && ov_x > 0.45)
          end
          unless backed
            fs_findings << { rule: 'posicion_de_mando', entity: anchor[:name], severity: 'WARN', detail: 'Sin respaldo de muro solido cercano (<0.25 m).' }
            fs_recs << "Apoya '#{anchor[:name]}' contra un muro solido con vision diagonal hacia la puerta de ingreso."
          end
        end

        # 2. Direct door-to-bed alignment ("Posicion Ataud") & clear entry Chi flow
        doors.each do |dr|
          dr_cx = (dr[:min_x] + dr[:max_x]) / 2.0
          dr_cy = (dr[:min_y] + dr[:max_y]) / 2.0
          beds.each do |bd|
            bd_cx = (bd[:min_x] + bd[:max_x]) / 2.0
            bd_cy = (bd[:min_y] + bd[:max_y]) / 2.0
            aligned_x = (dr_cx - bd_cx).abs < 0.45 && (dr_cy - bd_cy).abs > 0.8
            aligned_y = (dr_cy - bd_cy).abs < 0.45 && (dr_cx - bd_cx).abs > 0.8
            if aligned_x || aligned_y
              fs_findings << { rule: 'alineacion_puerta_cama', entity: bd[:name], severity: 'WARN', detail: "Alineada directamente frente a '#{dr[:name]}'." }
              fs_recs << "Desplaza '#{bd[:name]}' en diagonal respecto a '#{dr[:name]}' o interpone una banqueta/celosia."
            end
          end

          # Entry obstacle < 0.75 m from door center
          items.each do |obs|
            next if obs[:is_wall] || obs.equal?(dr) || obs[:name].upcase.match?(/ALFOMBRA|RUG|PUERTA|DOOR|VENTANA/)

            ocx = (obs[:min_x] + obs[:max_x]) / 2.0
            ocy = (obs[:min_y] + obs[:max_y]) / 2.0
            if Math.hypot(ocx - dr_cx, ocy - dr_cy) < 0.75
              fs_findings << { rule: 'flujo_chi_ingreso', entity: obs[:name], severity: 'WARN', detail: "Obstaculo a menos de 0.75 m del ingreso '#{dr[:name]}'." }
              fs_recs << "Despeja el acceso '#{dr[:name]}' moviendo '#{obs[:name]}' para permitir libre circulacion de Chi."
            end
          end
        end

        # 3. Mirror facing bed check
        if !beds.empty? && !mirrors.empty?
          beds.each do |bd|
            mirrors.each do |mr|
              ov_x = [bd[:max_x], mr[:max_x]].min - [bd[:min_x], mr[:min_x]].max
              ov_y = [bd[:max_y], mr[:max_y]].min - [bd[:min_y], mr[:min_y]].max
              if ov_x > 0.35 || ov_y > 0.35
                fs_findings << { rule: 'espejo_frente_a_cama', entity: mr[:name], severity: 'WARN', detail: "Espejo '#{mr[:name]}' potencialmente reflejando '#{bd[:name]}'." }
                fs_recs << "Reubica '#{mr[:name]}' lateralmente para que no refleje directamente la cama."
              end
            end
          end
        end

        fs_score = [100 - fs_findings.length * 15, 25].max
        feng_shui_report = {
          status: fs_findings.empty? ? 'PASS' : 'WARN',
          score: fs_score,
          findings_count: fs_findings.length,
          findings: fs_findings.first(15),
          recommendations: fs_recs.uniq.first(10)
        }
      end

      status = if !collisions.empty?
                 'FAIL'
               elsif !tight_clearances.empty? || !floating_items.empty?
                 'WARN'
               else
                 'PASS'
               end

      out_res = {
        status: status,
        entities_audited: items.length,
        min_walkway_m: min_walkway_m,
        collisions_count: collisions.length,
        collisions: collisions.first(20),
        tight_clearances_count: tight_clearances.length,
        tight_clearances: tight_clearances.first(20),
        floating_items_count: floating_items.length,
        floating_items: floating_items.first(20)
      }
      out_res[:feng_shui] = feng_shui_report if feng_shui_report
      out_res
    end

    def cmd_extract_web_mesh(params)
      exclude_tags = (params['exclude_tags'] || %w[05_ARQ_COTAS]).map(&:upcase)
      hide_ceiling = params.key?('hide_ceiling') ? !!params['hide_ceiling'] : false
      exclude_tags << '01_ARQ_TECHO' if hide_ceiling && !exclude_tags.include?('01_ARQ_TECHO')
      max_tris = (params['max_triangles'] || 80_000).to_i
      floor_h = (params['floor_height_m'] || 2.85).to_f
      floor_h = 2.85 if floor_h <= 0.5

      bb_all = model.bounds
      model_h_m = bb_all.empty? ? 2.8 : to_m(bb_all.height)
      min_z_all_m = bb_all.empty? ? 0.0 : to_m(bb_all.min.z)
      is_multifloor_model = model_h_m > (floor_h * 1.25)

      detect_floor = lambda do |label_text, z_m|
        txt = label_text.to_s.upcase
        return 'Sotano' if txt.match?(/\b(SOTANO|S[OÓ]TANO|BASEMENT|SUBSUELO|P0)\b/)
        return 'Azotea' if txt.match?(/\b(AZOTEA|ROOF|ROOFTOP|TERRAZA_ALTA)\b/)

        if (m = txt.match(/(?:^|[\s_\-\/])(?:PISO|NIVEL|PLANTA|LEVEL|FL|P|N)[\s_\-]?([1-9])(?:$|[\s_\-\/])/))
          return "Piso #{m[1]}"
        end
        return 'Piso 1' if txt.match?(/\b(PRIMER|PB|PLANTA_BAJA)\b/)
        return 'Piso 2' if txt.match?(/\b(SEGUNDO)\b/)
        return 'Piso 3' if txt.match?(/\b(TERCER)\b/)

        if is_multifloor_model && !z_m.nil?
          rel_z = z_m - min_z_all_m
          return 'Sotano' if rel_z < -0.35

          idx = (rel_z / floor_h).floor + 1
          return "Piso #{[idx, 1].max}"
        end
        'Piso 1'
      end

      buckets = {}
      tri_total = 0

      collect_faces = lambda do |ents, parent_tr, parent_mat, parent_tag, parent_name, depth|
        return if depth > 6 || tri_total >= max_tris

        ents.each do |e|
          break if tri_total >= max_tris
          next if e.respond_to?(:hidden?) && e.hidden?

          lyr = e.respond_to?(:layer) && e.layer ? e.layer.name.to_s : parent_tag
          next if e.respond_to?(:layer) && e.layer && !e.layer.visible?
          next if exclude_tags.include?(lyr.upcase)

          if e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
            sub_mat = e.material || parent_mat
            sub_tr = parent_tr * e.transformation
            sub_name = e.name.to_s.empty? ? parent_name : "#{parent_name} #{e.name}"
            sub_ents = e.respond_to?(:entities) ? e.entities : e.definition.entities
            collect_faces.call(sub_ents, sub_tr, sub_mat, lyr, sub_name, depth + 1)
          elsif e.is_a?(Sketchup::Face)
            mat = e.material || e.back_material || parent_mat
            hex = '#D6D2CB'
            alpha = 1.0
            if mat && mat.respond_to?(:color) && mat.color
              c = mat.color
              hex = format('#%02X%02X%02X', c.red, c.green, c.blue)
              alpha = mat.alpha.to_f.round(2) if mat.respond_to?(:alpha)
            end

            pm = e.mesh(0)
            pts_m = pm.points.map do |pt|
              wp = pt.transform(parent_tr)
              [wp.x.to_m.round(4), wp.y.to_m.round(4), wp.z.to_m.round(4)]
            end
            next if pts_m.empty?

            avg_z = pts_m.reduce(0.0) { |acc, p| acc + p[2] } / pts_m.length.to_f
            floor_name = detect_floor.call("#{lyr} #{parent_name}", avg_z)

            bkey = "#{floor_name}|#{lyr}|#{hex}|#{alpha}"
            bucket = (buckets[bkey] ||= { name: "#{floor_name} | #{lyr}", floor: floor_name, tag: lyr, color_hex: hex, alpha: alpha, vertices: [], indices: [] })

            base_idx = bucket[:vertices].length
            pts_m.each { |p| bucket[:vertices] << p }
            pm.polygons.each do |poly|
              next unless poly.length >= 3
              break if tri_total >= max_tris

              i0 = poly[0].abs - 1
              i1 = poly[1].abs - 1
              i2 = poly[2].abs - 1
              bucket[:indices].push(base_idx + i0, base_idx + i1, base_idx + i2)
              tri_total += 1
            end
          end
        end
      end

      collect_faces.call(model.active_entities, Geom::Transformation.new, nil, 'Model', '', 0)

      all_section_planes = model.active_entities.grep(Sketchup::SectionPlane).map do |sp|
        pl = sp.get_plane
        nx, ny, nz = pl[0].to_f, pl[1].to_f, pl[2].to_f
        nlen = Math.sqrt(nx * nx + ny * ny + nz * nz)
        nlen = 1.0 if nlen < 1e-9
        {
          name: (sp.respond_to?(:name) && !sp.name.to_s.empty?) ? sp.name.to_s : "Corte_#{sp.persistent_id}",
          symbol: sp.respond_to?(:symbol) ? sp.symbol.to_s : '',
          active: sp.active?,
          plane_m: [(nx / nlen).round(5), (ny / nlen).round(5), (nz / nlen).round(5), pl[3].to_f.to_m.round(4)]
        }
      end

      pages = model.pages
      prev_page = pages.selected_page
      prev_trans = model.options['PageOptions']['ShowTransition'] rescue nil
      cameras = []
      begin
        model.options['PageOptions']['ShowTransition'] = false if !prev_trans.nil? && !pages.empty?
        pages.each do |pg|
          cam = pg.camera
          next unless cam

          eye = cam.eye
          tgt = cam.target
          scene_sp = nil
          if !all_section_planes.empty?
            begin
              pages.selected_page = pg
              cuts_on = model.rendering_options['DisplaySectionCuts']
              if cuts_on
                act_sp = model.active_entities.grep(Sketchup::SectionPlane).find(&:active?)
                if act_sp
                  pl = act_sp.get_plane
                  nx, ny, nz = pl[0].to_f, pl[1].to_f, pl[2].to_f
                  nlen = Math.sqrt(nx * nx + ny * ny + nz * nz)
                  nlen = 1.0 if nlen < 1e-9
                  scene_sp = {
                    name: (act_sp.respond_to?(:name) && !act_sp.name.to_s.empty?) ? act_sp.name.to_s : pg.name,
                    symbol: act_sp.respond_to?(:symbol) ? act_sp.symbol.to_s : '',
                    plane_m: [(nx / nlen).round(5), (ny / nlen).round(5), (nz / nlen).round(5), pl[3].to_f.to_m.round(4)]
                  }
                end
              end
            rescue StandardError
              scene_sp = nil
            end
          end

          cam_floor = detect_floor.call(pg.name, tgt.z.to_m.to_f)
          cam_entry = {
            name: pg.name,
            floor: cam_floor,
            fov_deg: cam.perspective? ? cam.fov.round(1) : 45.0,
            eye_m: [eye.x.to_m.round(3), eye.y.to_m.round(3), eye.z.to_m.round(3)],
            target_m: [tgt.x.to_m.round(3), tgt.y.to_m.round(3), tgt.z.to_m.round(3)]
          }
          cam_entry[:section_plane] = scene_sp if scene_sp
          cameras << cam_entry
        end
      ensure
        pages.selected_page = prev_page if prev_page && prev_page.valid?
        model.options['PageOptions']['ShowTransition'] = prev_trans unless prev_trans.nil?
      end

      {
        meshes: buckets.values,
        triangles_total: tri_total,
        cameras: cameras,
        section_planes: all_section_planes,
        floor_height_m: floor_h
      }
    end

    def cmd_export_section_parallel_2d(params)
      sp_name = (params['section_plane_name'] || params['name'] || '').to_s.strip
      planes = model.active_entities.grep(Sketchup::SectionPlane)
      sp = nil
      unless sp_name.empty?
        sp = planes.find { |s| (s.respond_to?(:name) && s.name.casecmp?(sp_name)) || (s.respond_to?(:symbol) && s.symbol.casecmp?(sp_name)) || s.persistent_id.to_s == sp_name }
      end
      sp ||= planes.find(&:active?)

      # Determine cutting plane (nx, ny, nz, d_m) in meters: n·p + d_m >= 0 is the KEPT visible side
      if sp
        pl = sp.get_plane
        nx = pl[0].to_f
        ny = pl[1].to_f
        nz = pl[2].to_f
        nlen = Math.sqrt(nx * nx + ny * ny + nz * nz)
        nlen = 1.0 if nlen < 1e-9
        nx /= nlen
        ny /= nlen
        nz /= nlen
        d_m = pl[3].to_f.to_m.to_f
        label = (params['label'] || (sp.respond_to?(:symbol) && !sp.symbol.to_s.empty? ? "#{sp.symbol}-#{sp.symbol}'" : nil) || (sp.respond_to?(:name) && !sp.name.to_s.empty? ? sp.name : "A-A'")).to_s
      else
        orient = (params['orientation'] || 'horizontal').to_s.downcase
        coord_m = (params['coord_m'] || 1.5).to_f
        flip = !!params['flip']
        sign = flip ? -1.0 : 1.0
        case orient
        when 'plan', 'z'
          nx, ny, nz = 0.0, 0.0, -sign
          d_m = -(nz * coord_m)
        when 'vertical_x', 'vertical', 'x'
          nx, ny, nz = sign, 0.0, 0.0
          d_m = -(nx * coord_m)
        else
          nx, ny, nz = 0.0, sign, 0.0
          d_m = -(ny * coord_m)
        end
        label = (params['label'] || (orient.start_with?('v') || orient == 'x' ? "B-B'" : "A-A'")).to_s
      end

      # Build right-handed orthonormal 2D basis (u_axis, v_axis) looking along +n (into the kept side)
      is_plan = nz.abs > 0.9
      if is_plan
        ux, uy, uz = 1.0, 0.0, 0.0
        vx, vy, vz = 0.0, 1.0, 0.0
        orientation_out = 'plan'
        look_dir = nz < 0 ? 'down' : 'up'
        cut_coord_m = (-d_m / nz).round(3)
      else
        # right = n x Z = (ny, -nx, 0) normalized
        rlen = Math.sqrt(nx * nx + ny * ny)
        rlen = 1.0 if rlen < 1e-9
        ux = ny / rlen
        uy = -nx / rlen
        uz = 0.0
        vx, vy, vz = 0.0, 0.0, 1.0
        if ny.abs >= nx.abs
          orientation_out = 'horizontal'
          look_dir = ny >= 0 ? 'north' : 'south'
          cut_coord_m = (-d_m / ny).round(3)
        else
          orientation_out = 'vertical'
          look_dir = nx >= 0 ? 'east' : 'west'
          cut_coord_m = (-d_m / nx).round(3)
        end
      end

      proj_uv = lambda do |px, py, pz|
        [px * ux + py * uy + pz * uz, px * vx + py * vy + pz * vz]
      end
      signed_d = lambda do |px, py, pz|
        nx * px + ny * py + nz * pz + d_m
      end

      exclude_tags = (params['exclude_tags'] || %w[05_ARQ_COTAS]).map(&:upcase)
      depth_limit = params['depth_limit_m'] ? params['depth_limit_m'].to_f : 12.0
      max_bg_segs = (params['max_background_segments'] || 6000).to_i

      cut_segments = []
      bg_segments = []
      bg_segments_3d = []
      occluder_triangles = []
      seen_cut = {}
      seen_bg = {}
      max_occluders = (params['max_occluders'] || 8000).to_i
      min_u = Float::INFINITY
      max_u = -Float::INFINITY
      min_v = Float::INFINITY
      max_v = -Float::INFINITY

      record_bounds = lambda do |u0, v0, u1, v1|
        min_u = u0 if u0 < min_u
        min_u = u1 if u1 < min_u
        max_u = u0 if u0 > max_u
        max_u = u1 if u1 > max_u
        min_v = v0 if v0 < min_v
        min_v = v1 if v1 < min_v
        max_v = v0 if v0 > max_v
        max_v = v1 if v1 > max_v
      end

      cad_layer_for = lambda do |tag_name, ent_name|
        up = "#{tag_name} #{ent_name}".upcase
        if up.include?('MURO') || up.include?('PISO') || up.include?('TECHO') || up.include?('LOSA')
          'A-MUROS'
        elsif up.include?('VANO') || up.include?('PUERTA') || up.include?('VENTANA')
          'A-PUERTAS-VENTANAS'
        elsif up.include?('CARPINT') || up.include?('LIBRERO') || up.include?('CLOSET') || up.include?('TV') || up.include?('LISTON')
          'A-CARPINTERIA'
        elsif up.include?('ILUM') || up.include?('LAMPARA')
          'A-ILUMINACION'
        else
          'A-MOBILIARIO'
        end
      end

      walk_geom = lambda do |ents, parent_tr, parent_tag, parent_name, parent_mat, depth|
        return if depth > 6

        ents.each do |e|
          next if e.respond_to?(:hidden?) && e.hidden?

          lyr = e.respond_to?(:layer) && e.layer ? e.layer.name.to_s : parent_tag
          next if e.respond_to?(:layer) && e.layer && !e.layer.visible?
          next if exclude_tags.include?(lyr.upcase)

          if e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
            sub_tr = parent_tr * e.transformation
            sub_name = e.name.to_s.empty? ? parent_name : e.name.to_s
            sub_mat = e.material || parent_mat
            sub_ents = e.respond_to?(:entities) ? e.entities : e.definition.entities
            walk_geom.call(sub_ents, sub_tr, lyr, sub_name, sub_mat, depth + 1)
          elsif e.is_a?(Sketchup::Face)
            fmat = e.material || e.back_material || parent_mat
            f_alpha = (fmat && fmat.respond_to?(:alpha)) ? fmat.alpha.to_f : 1.0
            is_opaque = f_alpha >= 0.85

            # Intersect face triangles with exact SectionPlane AND record opaque HLR occluders
            pm = e.mesh(0)
            pts_m = pm.points.map do |pt|
              wp = pt.transform(parent_tr)
              [wp.x.to_m.to_f, wp.y.to_m.to_f, wp.z.to_m.to_f]
            end
            pm.polygons.each do |poly|
              next unless poly.length >= 3

              tri = [pts_m[poly[0].abs - 1], pts_m[poly[1].abs - 1], pts_m[poly[2].abs - 1]]
              dists = tri.map { |p| signed_d.call(p[0], p[1], p[2]) }
              next if dists.all? { |d| d < -1e-4 }

              # Record opaque triangle behind cut plane for analytical Hidden Line Removal (HLR)
              if is_opaque && occluder_triangles.length < max_occluders && dists.all? { |d| d >= -0.02 } && dists.any? { |d| d <= depth_limit }
                tu0, tv0 = proj_uv.call(tri[0][0], tri[0][1], tri[0][2])
                tu1, tv1 = proj_uv.call(tri[1][0], tri[1][1], tri[1][2])
                tu2, tv2 = proj_uv.call(tri[2][0], tri[2][1], tri[2][2])
                area2 = ((tu1 - tu0) * (tv2 - tv0) - (tu2 - tu0) * (tv1 - tv0)).abs
                if area2 > 1e-4
                  occluder_triangles << [
                    tu0.round(3), tv0.round(3), dists[0].round(3),
                    tu1.round(3), tv1.round(3), dists[1].round(3),
                    tu2.round(3), tv2.round(3), dists[2].round(3)
                  ]
                end
              end

              next if dists.all? { |d| d > 1e-4 }

              hits = []
              [[0, 1], [1, 2], [2, 0]].each do |i, j|
                di = dists[i]
                dj = dists[j]
                if di.abs <= 1e-4
                  hits << tri[i]
                elsif (di < 0.0 && dj > 0.0) || (di > 0.0 && dj < 0.0)
                  t = di / (di - dj)
                  pi = tri[i]
                  pj = tri[j]
                  hits << [pi[0] + t * (pj[0] - pi[0]), pi[1] + t * (pj[1] - pi[1]), pi[2] + t * (pj[2] - pi[2])]
                end
              end
              next if hits.length < 2

              u0, v0 = proj_uv.call(hits[0][0], hits[0][1], hits[0][2])
              u1, v1 = proj_uv.call(hits[1][0], hits[1][1], hits[1][2])
              next if Math.hypot(u1 - u0, v1 - v0) < 0.008

              r0 = [u0.round(3), v0.round(3)]
              r1 = [u1.round(3), v1.round(3)]
              key = r0[0] < r1[0] || (r0[0] == r1[0] && r0[1] <= r1[1]) ? [r0, r1] : [r1, r0]
              next if seen_cut[key]

              seen_cut[key] = true
              cut_segments << [r0[0], r0[1], r1[0], r1[1]]
              record_bounds.call(r0[0], r0[1], r1[0], r1[1])
            end
          elsif e.is_a?(Sketchup::Edge) && bg_segments.length < max_bg_segs
            next if e.soft? || e.smooth?

            p0 = e.start.position.transform(parent_tr)
            p1 = e.end.position.transform(parent_tr)
            a = [p0.x.to_m.to_f, p0.y.to_m.to_f, p0.z.to_m.to_f]
            b = [p1.x.to_m.to_f, p1.y.to_m.to_f, p1.z.to_m.to_f]
            da = signed_d.call(a[0], a[1], a[2])
            db = signed_d.call(b[0], b[1], b[2])
            next if da < -0.005 && db < -0.005
            next if da > depth_limit && db > depth_limit

            # Clip edge against cutting plane (da >= 0)
            if da < 0.0 && db >= 0.0
              t = da / (da - db)
              a = [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])]
              da = 0.0
            elsif db < 0.0 && da >= 0.0
              t = da / (da - db)
              b = [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])]
              db = 0.0
            end

            u0, v0 = proj_uv.call(a[0], a[1], a[2])
            u1, v1 = proj_uv.call(b[0], b[1], b[2])
            next if Math.hypot(u1 - u0, v1 - v0) < 0.01

            r0 = [u0.round(3), v0.round(3)]
            r1 = [u1.round(3), v1.round(3)]
            key = r0[0] < r1[0] || (r0[0] == r1[0] && r0[1] <= r1[1]) ? [r0, r1] : [r1, r0]
            next if seen_bg[key]

            seen_bg[key] = true
            clyr = cad_layer_for.call(lyr, parent_name)
            bg_segments << [r0[0], r0[1], r1[0], r1[1], clyr]
            bg_segments_3d << [r0[0], r0[1], da.round(3), r1[0], r1[1], db.round(3), clyr]
            record_bounds.call(r0[0], r0[1], r1[0], r1[1])
          end
        end
      end

      walk_geom.call(model.active_entities, Geom::Transformation.new, 'Untagged', 'Model', nil, 0)

      # Optional Native SketchUp Parallel-Projection 2D Graphic DWG/DXF export
      native_export = nil
      out_dwg = (params['export_native_dwg_path'] || '').to_s.strip
      unless out_dwg.empty?
        view = model.active_view
        prev_cam = view.camera.clone
        prev_active_sp = planes.find(&:active?)
        prev_cuts = model.rendering_options['DisplaySectionCuts']
        prev_planes = model.rendering_options['DisplaySectionPlanes']
        begin
          FileUtils.mkdir_p(File.dirname(out_dwg))
          sp.activate if sp
          model.rendering_options['DisplaySectionCuts'] = true
          model.rendering_options['DisplaySectionPlanes'] = false

          bb = model.bounds
          ctr = bb.center
          dist = [bb.diagonal, 4.0.m].max
          eye = Geom::Point3d.new(ctr.x - nx * dist, ctr.y - ny * dist, ctr.z - nz * dist)
          up_vec = is_plan ? Geom::Vector3d.new(0, 1, 0) : Geom::Vector3d.new(0, 0, 1)
          cam = Sketchup::Camera.new(eye, ctr, up_vec, false)
          view.camera = cam
          view.zoom_extents
          ok = model.export(out_dwg, false)
          native_export = { exported: !!ok, path: out_dwg, parallel_projection: true }
        ensure
          view.camera = prev_cam
          prev_active_sp.activate if prev_active_sp && prev_active_sp.valid?
          model.rendering_options['DisplaySectionCuts'] = prev_cuts
          model.rendering_options['DisplaySectionPlanes'] = prev_planes
        end
      end

      if min_u.infinite?
        min_u, max_u, min_v, max_v = 0.0, 4.0, 0.0, 2.6
      end

      {
        label: label,
        section_plane_name: sp && sp.respond_to?(:name) ? sp.name : nil,
        orientation: orientation_out,
        look_direction: look_dir,
        cut_coord_m: cut_coord_m,
        plane_normal: [nx.round(4), ny.round(4), nz.round(4)],
        cut_segments_count: cut_segments.length,
        background_segments_count: bg_segments.length,
        occluders_count: occluder_triangles.length,
        cut_segments_2d: cut_segments,
        background_segments_2d: bg_segments,
        background_segments_3d: bg_segments_3d,
        occluder_triangles: occluder_triangles,
        overall_bounds_2d: {
          min_u: min_u.round(3),
          max_u: max_u.round(3),
          min_v: min_v.round(3),
          max_v: max_v.round(3)
        },
        native_parallel_export: native_export
      }
    end
  end
end
