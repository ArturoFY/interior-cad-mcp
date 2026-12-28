# frozen_string_literal: true

require 'fileutils'
require_relative 'modeling_pro'
require_relative 'furniture_studio'

module InteriorCadMcp
  # Implements SketchUp 2025 modeling, inspection, library saving, 2D plan
  # extraction, viewport capture, and DXF/DWG export commands.
  # All coordinates and dimensions in params/results use METERS.
  module Commands
    extend ModelingPro
    extend FurnitureStudio

    ATTR_DICT = 'interior_cad_mcp'
    READ_ONLY_METHODS = %w[
      ping
      get_model_info
      list_entities
      get_selection
      inspect_model_deep
      extract_2d_plan
      extract_2d_elevation
      extract_2d_section
      export_section_parallel_2d
      compute_takeoff_boq
      audit_ergonomics_collisions
      extract_web_mesh
      capture_viewport
      export_2d_dxf
      export_dwg
      export_layout_vector
      save_model
    ].freeze

    class << self
      def dispatch(method_name, params)
        handler = "cmd_#{method_name}"
        raise ArgumentError, "Unknown SketchUp method: #{method_name}" unless respond_to?(handler, true)

        if READ_ONLY_METHODS.include?(method_name)
          send(handler, params)
        else
          m = model
          m.start_operation("MCP: #{method_name}", true)
          begin
            result = send(handler, params)
            m.commit_operation
            result
          rescue StandardError => e
            m.abort_operation
            raise e
          end
        end
      end

      private

      def model
        m = Sketchup.active_model
        raise 'No active SketchUp model' unless m

        m
      end

      def to_m(length_val)
        length_val.to_m.round(4)
      end

      def bbox_to_hash(bb)
        {
          min: [to_m(bb.min.x), to_m(bb.min.y), to_m(bb.min.z)],
          max: [to_m(bb.max.x), to_m(bb.max.y), to_m(bb.max.z)],
          size: [to_m(bb.width), to_m(bb.depth), to_m(bb.height)]
        }
      end

      def ensure_tag(tag_name)
        return nil if tag_name.nil? || tag_name.to_s.strip.empty?

        name = tag_name.to_s.strip
        model.layers[name] || model.layers.add(name)
      end

      def hex_to_color(hex_str)
        clean = hex_str.to_s.strip.delete_prefix('#')
        raise ArgumentError, "Invalid hex color: #{hex_str}" unless clean.match?(/\A[0-9a-fA-F]{6}\z/)

        r = clean[0..1].to_i(16)
        g = clean[2..3].to_i(16)
        b = clean[4..5].to_i(16)
        Sketchup::Color.new(r, g, b)
      end

      def find_entity_by_name_or_id(identifier, entities = nil)
        target = identifier.to_s
        scope = entities || model.entities
        scope.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          return ent if ent.name == target || ent.persistent_id.to_s == target
        end
        # Fallback: search 1 level deeper inside groups/components
        if entities.nil?
          scope.each do |ent|
            next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)

            found = find_entity_by_name_or_id(target, ent.definition.entities)
            return found if found
          end
        end
        nil
      end

      def summarize_entity(ent, depth = 0, max_depth = 1)
        info = {
          persistent_id: ent.persistent_id,
          type: ent.is_a?(Sketchup::Group) ? 'Group' : 'ComponentInstance',
          name: ent.name,
          definition: ent.respond_to?(:definition) ? ent.definition.name : nil,
          tag: ent.layer.name,
          visible: ent.visible?,
          material: ent.material ? ent.material.name : nil,
          bounds_m: bbox_to_hash(ent.bounds)
        }
        if depth < max_depth && ent.respond_to?(:definition)
          children = []
          ent.definition.entities.each do |child|
            next unless child.is_a?(Sketchup::Group) || child.is_a?(Sketchup::ComponentInstance)

            children << summarize_entity(child, depth + 1, max_depth)
          end
          info[:children] = children unless children.empty?
        end
        info
      end

      # --- Inspection & Project Continuation Commands ---

      def cmd_ping(_params)
        {
          status: 'ok',
          sketchup_version: Sketchup.version,
          bridge_version: EXTENSION_VERSION,
          model_title: model.title.empty? ? '(Untitled)' : model.title,
          model_path: model.path
        }
      end

      def cmd_get_model_info(_params)
        m = model
        {
          title: m.title.empty? ? '(Untitled)' : m.title,
          path: m.path,
          sketchup_version: Sketchup.version,
          entity_count: m.entities.length,
          groups_count: m.entities.grep(Sketchup::Group).length,
          components_count: m.entities.grep(Sketchup::ComponentInstance).length,
          tags: m.layers.map { |l| { name: l.name, visible: l.visible? } },
          scenes: m.pages.map(&:name),
          materials_count: m.materials.length,
          selection_count: m.selection.length,
          bounds_m: m.bounds.empty? ? nil : bbox_to_hash(m.bounds)
        }
      end

      def cmd_list_entities(params)
        tag_filter = params['tag']
        items = []
        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next if tag_filter && ent.layer.name != tag_filter

          items << summarize_entity(ent, 0, 0)
        end
        { count: items.length, entities: items }
      end

      def cmd_get_selection(_params)
        sel = model.selection
        items = []
        sel.each do |ent|
          if ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
            items << summarize_entity(ent, 0, 1)
          else
            items << {
              type: ent.typename,
              persistent_id: ent.respond_to?(:persistent_id) ? ent.persistent_id : nil,
              tag: ent.respond_to?(:layer) ? ent.layer.name : nil
            }
          end
        end
        { count: items.length, selection: items }
      end

      def cmd_inspect_model_deep(params)
        max_depth = (params['max_depth'] || 2).to_i
        max_depth = [[max_depth, 0].max, 4].min
        m = model
        entities = []
        m.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)

          entities << summarize_entity(ent, 0, max_depth)
        end
        materials = m.materials.map do |mat|
          c = mat.color
          {
            name: mat.name,
            hex: format('#%02X%02X%02X', c.red, c.green, c.blue),
            has_texture: !mat.texture.nil?,
            alpha: mat.alpha.round(2)
          }
        end
        {
          title: m.title.empty? ? '(Untitled)' : m.title,
          path: m.path,
          bounds_m: m.bounds.empty? ? nil : bbox_to_hash(m.bounds),
          tags: m.layers.map { |l| { name: l.name, visible: l.visible? } },
          scenes: m.pages.map(&:name),
          materials: materials,
          entities: entities
        }
      end

      def cmd_create_tag(params)
        name = params.fetch('name').to_s.strip
        raise ArgumentError, 'Tag name cannot be empty' if name.empty?

        layer = ensure_tag(name)
        { name: layer.name, visible: layer.visible? }
      end

      def cmd_set_tag_visibility(params)
        name = params.fetch('name').to_s.strip
        visible = !!params.fetch('visible')
        layer = model.layers[name]
        raise ArgumentError, "Tag not found: #{name}" unless layer

        layer.visible = visible
        model.active_view.invalidate
        { name: layer.name, visible: layer.visible? }
      end

      def cmd_save_model(params)
        out_path = params['output_path']
        m = model
        if out_path && !out_path.to_s.strip.empty?
          dest = out_path.to_s
          FileUtils.mkdir_p(File.dirname(dest))
          ok = m.save_copy(dest)
          raise "Failed to save model copy to #{dest}" unless ok

          { saved: true, mode: 'copy', path: dest }
        else
          raise 'Model has not been saved yet; pass output_path to save it.' if m.path.empty?

          ok = m.save
          raise "Failed to save model to #{m.path}" unless ok

          { saved: true, mode: 'overwrite', path: m.path }
        end
      end

      # --- Modeling & Redesign Commands ---

      def cmd_create_wall(params)
        name = (params['name'] || "Wall_#{Time.now.to_i}").to_s
        x1 = params.fetch('x1').to_f
        y1 = params.fetch('y1').to_f
        x2 = params.fetch('x2').to_f
        y2 = params.fetch('y2').to_f
        z = (params['z'] || 0.0).to_f
        thickness = (params['thickness'] || 0.15).to_f
        height = (params['height'] || 2.60).to_f
        tag_name = params['tag'] || '01_ARQ_MUROS'

        dx = x2 - x1
        dy = y2 - y1
        length_m = Math.hypot(dx, dy)
        raise ArgumentError, 'Wall length must be > 0' if length_m < 1e-4

        angle_rad = Math.atan2(dy, dx)

        group = model.entities.add_group
        group.name = name
        tag = ensure_tag(tag_name)
        group.layer = tag if tag

        half_t = thickness / 2.0
        pts = [
          Geom::Point3d.new(0.m, -half_t.m, 0.m),
          Geom::Point3d.new(length_m.m, -half_t.m, 0.m),
          Geom::Point3d.new(length_m.m, half_t.m, 0.m),
          Geom::Point3d.new(0.m, half_t.m, 0.m)
        ]
        face = group.entities.add_face(pts)
        face.reverse! if face.normal.z < 0
        face.pushpull(height.m)

        tr_rot = Geom::Transformation.rotation(ORIGIN, Z_AXIS, angle_rad)
        tr_move = Geom::Transformation.translation(Geom::Point3d.new(x1.m, y1.m, z.m))
        group.transform!(tr_move * tr_rot)

        # Persist wall geometry metadata so cut_opening & extract_2d_plan are exact
        group.set_attribute(ATTR_DICT, 'kind', 'wall')
        group.set_attribute(ATTR_DICT, 'x1_m', x1)
        group.set_attribute(ATTR_DICT, 'y1_m', y1)
        group.set_attribute(ATTR_DICT, 'x2_m', x2)
        group.set_attribute(ATTR_DICT, 'y2_m', y2)
        group.set_attribute(ATTR_DICT, 'length_m', length_m)
        group.set_attribute(ATTR_DICT, 'thickness_m', thickness)
        group.set_attribute(ATTR_DICT, 'height_m', height)
        group.set_attribute(ATTR_DICT, 'openings_json', '[]')

        if params['color_hex']
          mat = model.materials.add("Mat_#{name}_#{Time.now.to_i}")
          mat.color = hex_to_color(params['color_hex'])
          group.material = mat
        end

        {
          name: group.name,
          persistent_id: group.persistent_id,
          length_m: length_m.round(4),
          thickness_m: thickness,
          height_m: height,
          tag: group.layer.name,
          bounds_m: bbox_to_hash(group.bounds)
        }
      end

      def cmd_create_room_shell(params)
        prefix = (params['name_prefix'] || 'Room').to_s
        width = params.fetch('width').to_f
        depth = params.fetch('depth').to_f
        height = (params['height'] || 2.60).to_f
        wall_t = (params['wall_thickness'] || 0.15).to_f
        ox = (params['origin_x'] || 0.0).to_f
        oy = (params['origin_y'] || 0.0).to_f
        oz = (params['origin_z'] || 0.0).to_f
        include_ceiling = params.key?('include_ceiling') ? !!params['include_ceiling'] : true
        slab_t = (params['slab_thickness'] || 0.15).to_f

        created = {}

        floor_g = model.entities.add_group
        floor_g.name = "#{prefix}_Floor"
        floor_g.layer = ensure_tag('01_ARQ_PISO')
        floor_g.set_attribute(ATTR_DICT, 'kind', 'floor')
        f_pts = [
          Geom::Point3d.new((ox - wall_t).m, (oy - wall_t).m, (oz - slab_t).m),
          Geom::Point3d.new((ox + width + wall_t).m, (oy - wall_t).m, (oz - slab_t).m),
          Geom::Point3d.new((ox + width + wall_t).m, (oy + depth + wall_t).m, (oz - slab_t).m),
          Geom::Point3d.new((ox - wall_t).m, (oy + depth + wall_t).m, (oz - slab_t).m)
        ]
        f_face = floor_g.entities.add_face(f_pts)
        f_face.reverse! if f_face.normal.z < 0
        f_face.pushpull(slab_t.m)
        created[:floor] = floor_g.name

        half = wall_t / 2.0
        wall_specs = [
          ["#{prefix}_Wall_South", ox - wall_t, oy - half, ox + width + wall_t, oy - half],
          ["#{prefix}_Wall_North", ox - wall_t, oy + depth + half, ox + width + wall_t, oy + depth + half],
          ["#{prefix}_Wall_West", ox - half, oy, ox - half, oy + depth],
          ["#{prefix}_Wall_East", ox + width + half, oy, ox + width + half, oy + depth]
        ]
        created[:walls] = wall_specs.map do |wname, wx1, wy1, wx2, wy2|
          cmd_create_wall(
            'name' => wname,
            'x1' => wx1, 'y1' => wy1,
            'x2' => wx2, 'y2' => wy2,
            'z' => oz,
            'thickness' => wall_t,
            'height' => height,
            'tag' => '01_ARQ_MUROS'
          )
        end

        if include_ceiling
          ceil_g = model.entities.add_group
          ceil_g.name = "#{prefix}_Ceiling"
          ceil_g.layer = ensure_tag('01_ARQ_TECHO')
          ceil_g.set_attribute(ATTR_DICT, 'kind', 'ceiling')
          c_pts = [
            Geom::Point3d.new((ox - wall_t).m, (oy - wall_t).m, (oz + height).m),
            Geom::Point3d.new((ox + width + wall_t).m, (oy - wall_t).m, (oz + height).m),
            Geom::Point3d.new((ox + width + wall_t).m, (oy + depth + wall_t).m, (oz + height).m),
            Geom::Point3d.new((ox - wall_t).m, (oy + depth + wall_t).m, (oz + height).m)
          ]
          c_face = ceil_g.entities.add_face(c_pts)
          c_face.reverse! if c_face.normal.z < 0
          c_face.pushpull(slab_t.m)
          created[:ceiling] = ceil_g.name
        end

        {
          room_clear_size_m: [width, depth, height],
          wall_thickness_m: wall_t,
          created: created
        }
      end

      def cmd_cut_opening(params)
        wall_id = params.fetch('wall_name')
        wall = find_entity_by_name_or_id(wall_id)
        raise ArgumentError, "Wall group not found: #{wall_id}" unless wall.is_a?(Sketchup::Group)

        thickness = wall.get_attribute(ATTR_DICT, 'thickness_m')&.to_f || 0.15
        offset_m = params.fetch('offset_m').to_f
        width_m = params.fetch('width_m').to_f
        height_m = params.fetch('height_m').to_f
        sill_m = (params['sill_height_m'] || 0.0).to_f
        kind = sill_m <= 0.05 ? 'door' : 'window'

        half_t = thickness / 2.0
        pts = [
          Geom::Point3d.new(offset_m.m, -half_t.m, sill_m.m),
          Geom::Point3d.new((offset_m + width_m).m, -half_t.m, sill_m.m),
          Geom::Point3d.new((offset_m + width_m).m, -half_t.m, (sill_m + height_m).m),
          Geom::Point3d.new(offset_m.m, -half_t.m, (sill_m + height_m).m)
        ]

        ents = wall.entities
        cut_face = ents.add_face(pts)
        raise 'Could not create opening face on wall (verify offset/dimensions stay inside wall)' unless cut_face

        push_dist = cut_face.normal.y > 0 ? thickness.m : -thickness.m
        cut_face.pushpull(push_dist)

        # Record opening metadata for clean 2D CAD plans
        raw_openings = wall.get_attribute(ATTR_DICT, 'openings_json') || '[]'
        openings = JSON.parse(raw_openings)
        openings << {
          'kind' => kind,
          'offset_m' => offset_m,
          'width_m' => width_m,
          'height_m' => height_m,
          'sill_height_m' => sill_m
        }
        wall.set_attribute(ATTR_DICT, 'openings_json', JSON.generate(openings))

        {
          wall: wall.name,
          kind: kind,
          opening_m: { offset: offset_m, width: width_m, height: height_m, sill: sill_m }
        }
      end

      def cmd_create_box_furniture(params)
        name = (params['name'] || "Furniture_#{Time.now.to_i}").to_s
        x = (params['x'] || 0.0).to_f
        y = (params['y'] || 0.0).to_f
        z = (params['z'] || 0.0).to_f
        w = params.fetch('width').to_f
        d = params.fetch('depth').to_f
        h = params.fetch('height').to_f
        rot_deg = (params['rotation_deg'] || 0.0).to_f
        tag_name = params['tag'] || '02_INT_MOBILIARIO'

        group = model.entities.add_group
        group.name = name
        tag = ensure_tag(tag_name)
        group.layer = tag if tag

        pts = [
          Geom::Point3d.new(0.m, 0.m, 0.m),
          Geom::Point3d.new(w.m, 0.m, 0.m),
          Geom::Point3d.new(w.m, d.m, 0.m),
          Geom::Point3d.new(0.m, d.m, 0.m)
        ]
        face = group.entities.add_face(pts)
        face.reverse! if face.normal.z < 0
        face.pushpull(h.m)

        tr_rot = Geom::Transformation.rotation(ORIGIN, Z_AXIS, rot_deg.degrees)
        tr_move = Geom::Transformation.translation(Geom::Point3d.new(x.m, y.m, z.m))
        group.transform!(tr_move * tr_rot)

        group.set_attribute(ATTR_DICT, 'kind', 'furniture')

        if params['color_hex']
          mat = model.materials.add("Mat_#{name}_#{Time.now.to_i}")
          mat.color = hex_to_color(params['color_hex'])
          group.material = mat
        end

        {
          name: group.name,
          persistent_id: group.persistent_id,
          tag: group.layer.name,
          bounds_m: bbox_to_hash(group.bounds)
        }
      end

      def cmd_transform_entity(params)
        ent = find_entity_by_name_or_id(params.fetch('entity_name'))
        raise ArgumentError, "Entity not found: #{params['entity_name']}" unless ent

        if params['move_m'].is_a?(Array) && params['move_m'].length == 3
          dx, dy, dz = params['move_m'].map(&:to_f)
          ent.transform!(Geom::Transformation.translation(Geom::Vector3d.new(dx.m, dy.m, dz.m)))
        end

        if params['set_position_m'].is_a?(Array) && params['set_position_m'].length == 3
          tx, ty, tz = params['set_position_m'].map(&:to_f)
          cur = ent.bounds.min
          vec = Geom::Vector3d.new(tx.m - cur.x, ty.m - cur.y, tz.m - cur.z)
          ent.transform!(Geom::Transformation.translation(vec))
        end

        if params['rotate_deg']
          deg = params['rotate_deg'].to_f
          center = ent.bounds.center
          pivot = Geom::Point3d.new(center.x, center.y, ent.bounds.min.z)
          ent.transform!(Geom::Transformation.rotation(pivot, Z_AXIS, deg.degrees))
        end

        if params['scale'].is_a?(Array) && params['scale'].length == 3
          sx, sy, sz = params['scale'].map(&:to_f)
          anchor = ent.bounds.min
          ent.transform!(Geom::Transformation.scaling(anchor, sx, sy, sz))
        end

        {
          name: ent.name,
          persistent_id: ent.persistent_id,
          bounds_m: bbox_to_hash(ent.bounds)
        }
      end

      def cmd_clear_non_structural(params)
        preserve_tags = Array(params['preserve_tags']).map(&:to_s)
        preserve_names = Array(params['preserve_names']).map(&:to_s)
        to_erase = []
        kept = []

        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)

          if preserve_tags.include?(ent.layer.name) || preserve_names.include?(ent.name)
            kept << ent.name
          else
            to_erase << ent
          end
        end

        removed_names = to_erase.map(&:name)
        to_erase.each { |e| e.erase! if e.valid? }

        {
          removed_count: removed_names.length,
          removed: removed_names,
          preserved_count: kept.length,
          preserved_tags: preserve_tags
        }
      end

      def cmd_place_skp_component(params)
        skp_path = params.fetch('skp_path').to_s
        raise ArgumentError, "SKP file not found: #{skp_path}" unless File.exist?(skp_path)

        name = params['name']
        x = (params['x'] || 0.0).to_f
        y = (params['y'] || 0.0).to_f
        z = (params['z'] || 0.0).to_f
        rot_deg = (params['rotation_deg'] || 0.0).to_f
        tag_name = params['tag'] || '02_INT_MOBILIARIO'

        defn = model.definitions.load(skp_path)
        tr_rot = Geom::Transformation.rotation(ORIGIN, Z_AXIS, rot_deg.degrees)
        tr_move = Geom::Transformation.translation(Geom::Point3d.new(x.m, y.m, z.m))
        inst = model.entities.add_instance(defn, tr_move * tr_rot)
        inst.name = name.to_s if name && !name.to_s.empty?
        tag = ensure_tag(tag_name)
        inst.layer = tag if tag

        bb = inst.bounds
        sx = params['target_width_m'] && bb.width > 0 ? (params['target_width_m'].to_f.m / bb.width) : 1.0
        sy = params['target_depth_m'] && bb.depth > 0 ? (params['target_depth_m'].to_f.m / bb.depth) : 1.0
        sz = params['target_height_m'] && bb.height > 0 ? (params['target_height_m'].to_f.m / bb.height) : 1.0
        if sx != 1.0 || sy != 1.0 || sz != 1.0
          anchor = Geom::Point3d.new(x.m, y.m, z.m)
          inst.transform!(Geom::Transformation.scaling(anchor, sx, sy, sz))
        end

        {
          name: inst.name,
          definition: defn.name,
          persistent_id: inst.persistent_id,
          tag: inst.layer.name,
          bounds_m: bbox_to_hash(inst.bounds)
        }
      end

      def cmd_save_entity_to_library(params)
        ent_id = params.fetch('entity_name')
        dest_path = params.fetch('output_path').to_s
        ent = find_entity_by_name_or_id(ent_id)
        raise ArgumentError, "Entity not found: #{ent_id}" unless ent

        FileUtils.mkdir_p(File.dirname(dest_path))

        # Convert Group to ComponentInstance (preserving name & tag) so definition.save_as works cleanly
        if ent.is_a?(Sketchup::Group)
          saved_name = ent.name
          saved_tag = ent.layer
          comp = ent.to_component
          comp.name = saved_name
          comp.layer = saved_tag
          comp.definition.name = saved_name unless saved_name.empty?
          defn = comp.definition
        else
          defn = ent.definition
        end

        ok = defn.save_as(dest_path)
        raise "SketchUp failed to save component to #{dest_path}" unless ok

        {
          saved: true,
          entity: ent_id,
          definition: defn.name,
          skp_path: dest_path
        }
      end

      def cmd_apply_material(params)
        target_id = params.fetch('entity_name')
        ent = find_entity_by_name_or_id(target_id)
        raise ArgumentError, "Entity not found: #{target_id}" unless ent

        mat_name = (params['material_name'] || "MCP_Mat_#{Time.now.to_i}").to_s
        mat = model.materials[mat_name] || model.materials.add(mat_name)
        mat.color = hex_to_color(params['color_hex']) if params['color_hex']

        if params['texture_path']
          tex = params['texture_path'].to_s
          raise ArgumentError, "Texture file not found: #{tex}" unless File.exist?(tex)

          mat.texture = tex
          if params['tile_width_m'] && params['tile_height_m']
            mat.texture.size = [params['tile_width_m'].to_f.m, params['tile_height_m'].to_f.m]
          end
        end

        mat.alpha = params['alpha'].to_f if params.key?('alpha')
        ent.material = mat
        { entity: ent.name, material: mat.name }
      end

      # --- 2D Plan Extraction & Export ---

      def collect_projected_segments_2d(container, parent_tr, seen, out, max_segs = 450)
        return if out.length >= max_segs

        container.entities.each do |sub|
          break if out.length >= max_segs

          if sub.is_a?(Sketchup::Edge)
            next if sub.soft? || sub.smooth? || sub.hidden?

            p1 = sub.start.position.transform(parent_tr)
            p2 = sub.end.position.transform(parent_tr)
            x1 = to_m(p1.x).round(3)
            y1 = to_m(p1.y).round(3)
            x2 = to_m(p2.x).round(3)
            y2 = to_m(p2.y).round(3)
            # Skip vertical-only edges or sub-5mm noise
            next if ((x2 - x1)**2 + (y2 - y1)**2) < 0.000025

            a = [x1, y1]
            b = [x2, y2]
            key = (a <=> b) <= 0 ? [a, b] : [b, a]
            next if seen[key]

            seen[key] = true
            out << [x1, y1, x2, y2]
          elsif sub.is_a?(Sketchup::Group)
            next unless sub.visible?

            collect_projected_segments_2d(sub, parent_tr * sub.transformation, seen, out, max_segs)
          elsif sub.is_a?(Sketchup::ComponentInstance)
            next unless sub.visible?

            collect_projected_segments_2d(sub.definition, parent_tr * sub.transformation, seen, out, max_segs)
          end
        end
      end

      def cmd_extract_2d_plan(params)
        exclude_tags = Array(params['exclude_tags'] || %w[01_ARQ_TECHO 01_ARQ_PISO 03_INT_ILUMINACION]).map(&:to_s)
        walls = []
        furniture = []
        min_x = Float::INFINITY
        min_y = Float::INFINITY
        max_x = -Float::INFINITY
        max_y = -Float::INFINITY

        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next unless ent.visible? && ent.layer.visible?
          next if exclude_tags.include?(ent.layer.name)

          bb = ent.bounds
          next if bb.empty?

          x0 = to_m(bb.min.x)
          y0 = to_m(bb.min.y)
          x1 = to_m(bb.max.x)
          y1 = to_m(bb.max.y)
          min_x = [min_x, x0].min
          min_y = [min_y, y0].min
          max_x = [max_x, x1].max
          max_y = [max_y, y1].max

          kind = ent.get_attribute(ATTR_DICT, 'kind')
          is_wall = (kind == 'wall') || ent.layer.name.upcase.include?('MURO')

          segs_2d = []
          seen_segs = {}
          src_container = ent.is_a?(Sketchup::ComponentInstance) ? ent.definition : ent
          collect_projected_segments_2d(src_container, ent.transformation, seen_segs, segs_2d, 450)

          if is_wall
            raw_openings = ent.get_attribute(ATTR_DICT, 'openings_json')
            openings = raw_openings ? JSON.parse(raw_openings) : []
            walls << {
              name: ent.name,
              tag: ent.layer.name,
              x1: ent.get_attribute(ATTR_DICT, 'x1_m')&.to_f,
              y1: ent.get_attribute(ATTR_DICT, 'y1_m')&.to_f,
              x2: ent.get_attribute(ATTR_DICT, 'x2_m')&.to_f,
              y2: ent.get_attribute(ATTR_DICT, 'y2_m')&.to_f,
              thickness: ent.get_attribute(ATTR_DICT, 'thickness_m')&.to_f || 0.15,
              bbox_2d: { min_x: x0, min_y: y0, max_x: x1, max_y: y1 },
              openings: openings,
              segments_2d: segs_2d
            }
          else
            # Extract actual 2D footprint corners of the entity's local bounding box transformed to world XY
            tr = ent.transformation
            lbb = ent.definition.bounds
            local_corners = [
              Geom::Point3d.new(lbb.min.x, lbb.min.y, lbb.min.z),
              Geom::Point3d.new(lbb.max.x, lbb.min.y, lbb.min.z),
              Geom::Point3d.new(lbb.max.x, lbb.max.y, lbb.min.z),
              Geom::Point3d.new(lbb.min.x, lbb.max.y, lbb.min.z)
            ]
            world_poly = local_corners.map do |pt|
              wp = pt.transform(tr)
              [to_m(wp.x), to_m(wp.y)]
            end

            furniture << {
              name: ent.name.empty? ? ent.definition.name : ent.name,
              tag: ent.layer.name,
              polygon_2d: world_poly,
              segments_2d: segs_2d,
              bbox_2d: { min_x: x0, min_y: y0, max_x: x1, max_y: y1 },
              width_m: (x1 - x0).round(3),
              depth_m: (y1 - y0).round(3),
              height_m: to_m(bb.height)
            }
          end
        end

        overall = if min_x.finite?
                    {
                      min_x: min_x, min_y: min_y, max_x: max_x, max_y: max_y,
                      width_m: (max_x - min_x).round(3),
                      depth_m: (max_y - min_y).round(3)
                    }
                  end

        {
          overall_bounds_2d: overall,
          walls_count: walls.length,
          furniture_count: furniture.length,
          walls: walls,
          furniture: furniture
        }
      end

      def project_pt_uvd(pt_world, axis)
        x = to_m(pt_world.x)
        y = to_m(pt_world.y)
        z = to_m(pt_world.z)
        case axis
        when 'north'
          [x.round(3), z.round(3), y.round(3)]
        when 'south'
          [(-x).round(3), z.round(3), (-y).round(3)]
        when 'east'
          [(-y).round(3), z.round(3), x.round(3)]
        when 'west'
          [y.round(3), z.round(3), (-x).round(3)]
        else
          [x.round(3), z.round(3), y.round(3)]
        end
      end

      def collect_projected_segments_elev(container, parent_tr, axis, seen, out, max_segs = 450, out_3d = nil, occluders = nil, parent_mat = nil, max_occ = 6000)
        return if out.length >= max_segs

        container.entities.each do |sub|
          break if out.length >= max_segs

          if sub.is_a?(Sketchup::Edge)
            next if sub.soft? || sub.smooth? || sub.hidden?

            p1 = sub.start.position.transform(parent_tr)
            p2 = sub.end.position.transform(parent_tr)
            u1, v1, d1 = project_pt_uvd(p1, axis)
            u2, v2, d2 = project_pt_uvd(p2, axis)

            next if ((u2 - u1)**2 + (v2 - v1)**2) < 0.000025

            a = [u1, v1]
            b = [u2, v2]
            key = (a <=> b) <= 0 ? [a, b, d1, d2] : [b, a, d2, d1]
            next if seen[key]

            seen[key] = true
            out << [u1, v1, u2, v2]
            out_3d << [u1, v1, d1, u2, v2, d2] if out_3d
          elsif sub.is_a?(Sketchup::Face) && occluders && occluders.length < max_occ
            next if sub.hidden?

            fmat = sub.material || sub.back_material || parent_mat
            f_alpha = (fmat && fmat.respond_to?(:alpha)) ? fmat.alpha.to_f : 1.0
            next if f_alpha < 0.85

            pm = sub.mesh(0)
            pts_uvd = pm.points.map { |pt| project_pt_uvd(pt.transform(parent_tr), axis) }
            pm.polygons.each do |poly|
              break if occluders.length >= max_occ
              next unless poly.length >= 3

              p0 = pts_uvd[poly[0].abs - 1]
              p1 = pts_uvd[poly[1].abs - 1]
              p2 = pts_uvd[poly[2].abs - 1]
              area2 = ((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])).abs
              next if area2 < 1e-4

              occluders << [p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]]
            end
          elsif sub.is_a?(Sketchup::Group)
            next unless sub.visible?

            collect_projected_segments_elev(sub, parent_tr * sub.transformation, axis, seen, out, max_segs, out_3d, occluders, sub.material || parent_mat, max_occ)
          elsif sub.is_a?(Sketchup::ComponentInstance)
            next unless sub.visible?

            collect_projected_segments_elev(sub.definition, parent_tr * sub.transformation, axis, seen, out, max_segs, out_3d, occluders, sub.material || parent_mat, max_occ)
          end
        end
      end

      def cmd_extract_2d_elevation(params)
        direction = (params['direction'] || 'north').to_s.downcase
        raise ArgumentError, "Invalid elevation direction: #{direction} (use north, south, east, west)" unless %w[north south east west].include?(direction)

        depth_slice_m = params['depth_slice_m'] ? params['depth_slice_m'].to_f : nil
        exclude_tags = Array(params['exclude_tags'] || %w[05_ARQ_COTAS]).map(&:to_s)
        mb = model.bounds
        items = []
        occluders = []
        min_u = Float::INFINITY
        min_v = Float::INFINITY
        max_u = -Float::INFINITY
        max_v = -Float::INFINITY

        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next unless ent.visible? && ent.layer.visible?
          next if exclude_tags.include?(ent.layer.name)

          bb = ent.bounds
          next if bb.empty?

          # Optional depth filter: only project elements within depth_slice_m of the target wall face
          if depth_slice_m && !mb.empty?
            case direction
            when 'north'
              next if to_m(bb.max.y) < (to_m(mb.max.y) - depth_slice_m)
            when 'south'
              next if to_m(bb.min.y) > (to_m(mb.min.y) + depth_slice_m)
            when 'east'
              next if to_m(bb.max.x) < (to_m(mb.max.x) - depth_slice_m)
            when 'west'
              next if to_m(bb.min.x) > (to_m(mb.min.x) + depth_slice_m)
            end
          end

          segs = []
          segs_3d = []
          seen = {}
          src = ent.is_a?(Sketchup::ComponentInstance) ? ent.definition : ent
          collect_projected_segments_elev(src, ent.transformation, direction, seen, segs, 450, segs_3d, occluders, ent.material)
          next if segs.empty?

          us = segs.flat_map { |s| [s[0], s[2]] }
          vs = segs.flat_map { |s| [s[1], s[3]] }
          ds = segs_3d.flat_map { |s| [s[2], s[5]] }
          u0, u1 = us.min, us.max
          v0, v1 = vs.min, vs.max
          min_u = [min_u, u0].min
          max_u = [max_u, u1].max
          min_v = [min_v, v0].min
          max_v = [max_v, v1].max

          items << {
            name: ent.name.empty? ? ent.definition.name : ent.name,
            tag: ent.layer.name,
            depth_min_m: ds.min.round(3),
            segments_2d: segs,
            segments_3d: segs_3d,
            bbox_2d: { min_u: u0, min_v: v0, max_u: u1, max_v: v1 },
            width_m: (u1 - u0).round(3),
            height_m: (v1 - v0).round(3)
          }
        end

        # Shift horizontal origin U so elevation starts cleanly at U = 0.00
        shift_u = min_u.finite? ? -min_u : 0.0
        if shift_u != 0.0
          items.each do |it|
            it[:segments_2d] = it[:segments_2d].map do |s|
              [(s[0] + shift_u).round(3), s[1], (s[2] + shift_u).round(3), s[3]]
            end
            it[:segments_3d] = it[:segments_3d].map do |s|
              [(s[0] + shift_u).round(3), s[1], s[2], (s[3] + shift_u).round(3), s[4], s[5]]
            end
            it[:bbox_2d][:min_u] = (it[:bbox_2d][:min_u] + shift_u).round(3)
            it[:bbox_2d][:max_u] = (it[:bbox_2d][:max_u] + shift_u).round(3)
          end
          occluders.map! do |t|
            [(t[0] + shift_u).round(3), t[1], t[2], (t[3] + shift_u).round(3), t[4], t[5], (t[6] + shift_u).round(3), t[7], t[8]]
          end
        end

        overall = if min_u.finite?
                    {
                      min_u: 0.0,
                      max_u: (max_u - min_u).round(3),
                      min_v: min_v.round(3),
                      max_v: max_v.round(3),
                      width_m: (max_u - min_u).round(3),
                      height_m: (max_v - min_v).round(3)
                    }
                  end

        {
          direction: direction,
          depth_slice_m: depth_slice_m,
          overall_bounds_2d: overall,
          items_count: items.length,
          occluders_count: occluders.length,
          occluder_triangles: occluders,
          items: items
        }
      end

      def cmd_extract_2d_section(params)
        orientation = (params['orientation'] || 'horizontal').to_s.downcase
        raise ArgumentError, "orientation must be 'horizontal' or 'vertical'" unless %w[horizontal vertical].include?(orientation)

        look_dir = (params['look_direction'] || (orientation == 'horizontal' ? 'north' : 'east')).to_s.downcase
        if orientation == 'horizontal' && !%w[north south].include?(look_dir)
          raise ArgumentError, "Horizontal section look_direction must be 'north' or 'south'"
        end
        if orientation == 'vertical' && !%w[east west].include?(look_dir)
          raise ArgumentError, "Vertical section look_direction must be 'east' or 'west'"
        end

        mb = model.bounds
        raise 'Active model is empty' if mb.empty?

        if params['cut_coord_m']
          cut_coord = params['cut_coord_m'].to_f
        elsif orientation == 'horizontal'
          cut_coord = ((to_m(mb.min.y) + to_m(mb.max.y)) / 2.0).round(3)
        else
          cut_coord = ((to_m(mb.min.x) + to_m(mb.max.x)) / 2.0).round(3)
        end

        exclude_tags = Array(params['exclude_tags'] || %w[05_ARQ_COTAS]).map(&:to_s)
        items = []
        occluders = []
        min_u = Float::INFINITY
        min_v = Float::INFINITY
        max_u = -Float::INFINITY
        max_v = -Float::INFINITY

        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next unless ent.visible? && ent.layer.visible?
          next if exclude_tags.include?(ent.layer.name)

          bb = ent.bounds
          next if bb.empty?

          # Filter out entities strictly behind the viewer (outside cut half-space)
          ent_min_x = to_m(bb.min.x)
          ent_max_x = to_m(bb.max.x)
          ent_min_y = to_m(bb.min.y)
          ent_max_y = to_m(bb.max.y)

          is_cut = false
          case look_dir
          when 'north'
            next if ent_max_y < (cut_coord - 0.02)

            is_cut = (ent_min_y <= cut_coord + 0.02) && (ent_max_y >= cut_coord - 0.02)
          when 'south'
            next if ent_min_y > (cut_coord + 0.02)

            is_cut = (ent_min_y <= cut_coord + 0.02) && (ent_max_y >= cut_coord - 0.02)
          when 'east'
            next if ent_max_x < (cut_coord - 0.02)

            is_cut = (ent_min_x <= cut_coord + 0.02) && (ent_max_x >= cut_coord - 0.02)
          when 'west'
            next if ent_min_x > (cut_coord + 0.02)

            is_cut = (ent_min_x <= cut_coord + 0.02) && (ent_max_x >= cut_coord - 0.02)
          end

          segs = []
          segs_3d = []
          seen = {}
          src = ent.is_a?(Sketchup::ComponentInstance) ? ent.definition : ent
          collect_projected_segments_elev(src, ent.transformation, look_dir, seen, segs, 450, segs_3d, occluders, ent.material)
          next if segs.empty?

          us = segs.flat_map { |s| [s[0], s[2]] }
          vs = segs.flat_map { |s| [s[1], s[3]] }
          ds = segs_3d.flat_map { |s| [s[2], s[5]] }
          u0, u1 = us.min, us.max
          v0, v1 = vs.min, vs.max
          min_u = [min_u, u0].min
          max_u = [max_u, u1].max
          min_v = [min_v, v0].min
          max_v = [max_v, v1].max

          kind = ent.get_attribute(ATTR_DICT, 'kind').to_s
          tag_up = ent.layer.name.upcase
          is_structural = %w[wall floor ceiling].include?(kind) ||
                          tag_up.include?('MURO') || tag_up.include?('PISO') || tag_up.include?('TECHO')

          items << {
            name: ent.name.empty? ? ent.definition.name : ent.name,
            tag: ent.layer.name,
            is_cut: is_cut && is_structural,
            is_structural: is_structural,
            depth_min_m: ds.min.round(3),
            segments_2d: segs,
            segments_3d: segs_3d,
            bbox_2d: { min_u: u0, min_v: v0, max_u: u1, max_v: v1 },
            width_m: (u1 - u0).round(3),
            height_m: (v1 - v0).round(3)
          }
        end

        shift_u = min_u.finite? ? -min_u : 0.0
        if shift_u != 0.0
          items.each do |it|
            it[:segments_2d] = it[:segments_2d].map do |s|
              [(s[0] + shift_u).round(3), s[1], (s[2] + shift_u).round(3), s[3]]
            end
            it[:segments_3d] = it[:segments_3d].map do |s|
              [(s[0] + shift_u).round(3), s[1], s[2], (s[3] + shift_u).round(3), s[4], s[5]]
            end
            it[:bbox_2d][:min_u] = (it[:bbox_2d][:min_u] + shift_u).round(3)
            it[:bbox_2d][:max_u] = (it[:bbox_2d][:max_u] + shift_u).round(3)
          end
          occluders.map! do |t|
            [(t[0] + shift_u).round(3), t[1], t[2], (t[3] + shift_u).round(3), t[4], t[5], (t[6] + shift_u).round(3), t[7], t[8]]
          end
        end

        overall = if min_u.finite?
                    {
                      min_u: 0.0,
                      max_u: (max_u - min_u).round(3),
                      min_v: min_v.round(3),
                      max_v: max_v.round(3),
                      width_m: (max_u - min_u).round(3),
                      height_m: (max_v - min_v).round(3)
                    }
                  end

        {
          label: (params['label'] || (orientation == 'horizontal' ? "A-A'" : "B-B'")).to_s,
          orientation: orientation,
          look_direction: look_dir,
          cut_coord_m: cut_coord,
          overall_bounds_2d: overall,
          items_count: items.length,
          occluders_count: occluders.length,
          occluder_triangles: occluders,
          items: items
        }
      end

      def cmd_compute_takeoff_boq(_params)
        floor_area_m2 = 0.0
        ceiling_area_m2 = 0.0
        walls_list = []
        openings_list = []
        furniture_items = []
        total_wall_gross_m2 = 0.0
        total_openings_m2 = 0.0
        total_baseboard_ml = 0.0

        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next unless ent.visible?

          bb = ent.bounds
          next if bb.empty?

          tag = ent.layer.name
          tag_up = tag.upcase
          kind = ent.get_attribute(ATTR_DICT, 'kind').to_s
          w_m = to_m(bb.width)
          d_m = to_m(bb.depth)
          h_m = to_m(bb.height)

          if kind == 'floor' || tag_up.include?('PISO')
            floor_area_m2 += (w_m * d_m)
          elsif kind == 'ceiling' || tag_up.include?('TECHO')
            ceiling_area_m2 += (w_m * d_m)
          elsif kind == 'wall' || tag_up.include?('MURO')
            len_m = ent.get_attribute(ATTR_DICT, 'length_m')&.to_f || [w_m, d_m].max
            wall_h = ent.get_attribute(ATTR_DICT, 'height_m')&.to_f || h_m
            gross = len_m * wall_h
            raw_ops = ent.get_attribute(ATTR_DICT, 'openings_json')
            ops = raw_ops ? JSON.parse(raw_ops) : []
            op_area = 0.0
            door_widths = 0.0
            ops.each do |op|
              ow = op['width_m'].to_f
              oh = op['height_m'].to_f
              op_area += ow * oh
              door_widths += ow if op['kind'] == 'door' || op['sill_height_m'].to_f <= 0.05
              openings_list << {
                wall: ent.name,
                kind: op['kind'] || 'opening',
                width_m: ow.round(2),
                height_m: oh.round(2),
                sill_height_m: op['sill_height_m'].to_f.round(2),
                area_m2: (ow * oh).round(2)
              }
            end
            net = [gross - op_area, 0.0].max
            baseboard = [len_m - door_widths, 0.0].max
            total_wall_gross_m2 += gross
            total_openings_m2 += op_area
            total_baseboard_ml += baseboard
            walls_list << {
              name: ent.name,
              length_m: len_m.round(2),
              height_m: wall_h.round(2),
              gross_area_m2: gross.round(2),
              openings_area_m2: op_area.round(2),
              net_paint_area_m2: net.round(2),
              baseboard_ml: baseboard.round(2)
            }
          elsif !tag_up.include?('COTA')
            furniture_items << {
              name: ent.name.empty? ? ent.definition.name : ent.name,
              tag: tag,
              material: ent.material ? ent.material.name : 'Sin asignar',
              width_m: w_m.round(2),
              depth_m: d_m.round(2),
              height_m: h_m.round(2)
            }
          end
        end

        {
          summary: {
            floor_area_m2: floor_area_m2.round(2),
            ceiling_area_m2: ceiling_area_m2.round(2),
            walls_gross_area_m2: total_wall_gross_m2.round(2),
            openings_area_m2: total_openings_m2.round(2),
            walls_net_paint_area_m2: [total_wall_gross_m2 - total_openings_m2, 0.0].max.round(2),
            baseboard_perimeter_ml: total_baseboard_ml.round(2),
            openings_count: openings_list.length,
            furniture_items_count: furniture_items.length
          },
          walls: walls_list,
          openings: openings_list,
          furniture: furniture_items
        }
      end

      def cmd_add_dimension_3d(params)
        p1_a = params.fetch('start_m')
        p2_a = params.fetch('end_m')
        off_a = params['offset_m'] || [0.0, 0.0, 0.25]
        tag_name = (params['tag'] || '05_ARQ_COTAS').to_s

        p1 = Geom::Point3d.new(p1_a[0].to_f.m, p1_a[1].to_f.m, p1_a[2].to_f.m)
        p2 = Geom::Point3d.new(p2_a[0].to_f.m, p2_a[1].to_f.m, p2_a[2].to_f.m)
        off = Geom::Vector3d.new(off_a[0].to_f.m, off_a[1].to_f.m, off_a[2].to_f.m)

        dim = model.entities.add_dimension_linear(p1, p2, off)
        tag = ensure_tag(tag_name)
        dim.layer = tag if tag

        {
          persistent_id: dim.persistent_id,
          tag: dim.layer.name,
          distance_m: p1.distance(p2).to_m.round(3),
          visible: tag.visible?
        }
      end

      def cmd_toggle_dimensions(params)
        tag_name = (params['tag'] || '05_ARQ_COTAS').to_s
        visible = !!params.fetch('visible')
        clear_all = !!params['clear']

        if clear_all
          dims = model.entities.grep(Sketchup::DimensionLinear).select { |d| d.layer.name == tag_name }
          count = dims.length
          dims.each { |d| d.erase! if d.valid? }
          return { tag: tag_name, cleared: count }
        end

        layer = ensure_tag(tag_name)
        layer.visible = visible
        model.active_view.invalidate
        { tag: layer.name, visible: layer.visible? }
      end

      def cmd_create_scene_camera(params)
        scene_name = params.fetch('name').to_s
        eye_a = params.fetch('eye_m')
        target_a = params.fetch('target_m')
        up_a = params['up'] || [0.0, 0.0, 1.0]
        fov = (params['fov_deg'] || 58.0).to_f
        perspective = params.key?('perspective') ? !!params['perspective'] : true
        two_point = params.key?('two_point_perspective') ? !!params['two_point_perspective'] : false

        eye = Geom::Point3d.new(eye_a[0].to_f.m, eye_a[1].to_f.m, eye_a[2].to_f.m)
        target = Geom::Point3d.new(target_a[0].to_f.m, target_a[1].to_f.m, target_a[2].to_f.m)
        up = Geom::Vector3d.new(up_a[0].to_f, up_a[1].to_f, up_a[2].to_f)

        cam = Sketchup::Camera.new(eye, target, up, perspective, fov)
        cam.perspective = perspective
        model.active_view.camera = cam

        if params['hide_tags'].is_a?(Array)
          params['hide_tags'].each do |tname|
            lyr = model.layers[tname.to_s]
            lyr.visible = false if lyr
          end
        end

        Sketchup.send_action('viewPerspective:') if two_point && perspective

        existing = model.pages[scene_name]
        page = existing || model.pages.add(scene_name)
        page.use_camera = true
        page.use_hidden_layers = true
        page.update(127)
        model.pages.selected_page = page
        model.active_view.invalidate

        {
          scene: page.name,
          perspective: perspective,
          fov_deg: fov,
          eye_m: eye_a,
          target_m: target_a
        }
      end

      def cmd_capture_viewport(params)
        out_path = params.fetch('output_path').to_s
        width = (params['width'] || 1600).to_i
        height = (params['height'] || 1000).to_i
        transparent = !!params['transparent']
        scene_name = params['scene_name']

        if scene_name && !scene_name.to_s.empty?
          page = model.pages[scene_name.to_s]
          raise ArgumentError, "Scene not found: #{scene_name}" unless page

          model.pages.selected_page = page
          model.active_view.camera = page.camera
          model.active_view.refresh
        end

        FileUtils.mkdir_p(File.dirname(out_path))
        ok = model.active_view.write_image(
          filename: out_path,
          width: width,
          height: height,
          antialias: true,
          transparent: transparent
        )
        raise "SketchUp failed to write viewport image to #{out_path}" unless ok

        { output_path: out_path, width: width, height: height, scene: scene_name }
      end

      def cmd_export_2d_dxf(params)
        export_cad_file(params, '.dxf')
      end

      def cmd_export_dwg(params)
        export_cad_file(params, '.dwg')
      end

      def export_cad_file(params, ext)
        out_path = params.fetch('output_path').to_s
        out_path = "#{out_path}#{ext}" unless out_path.downcase.end_with?(ext)
        scene_name = params['scene_name']
        if scene_name && !scene_name.to_s.empty?
          page = model.pages[scene_name.to_s]
          raise ArgumentError, "Scene not found: #{scene_name}" unless page

          model.pages.selected_page = page
          model.active_view.camera = page.camera
          model.active_view.refresh
        end

        FileUtils.mkdir_p(File.dirname(out_path))
        ok = model.export(out_path, false)
        raise "SketchUp failed to export #{ext.upcase} to #{out_path}" unless ok

        { output_path: out_path, format: ext.delete_prefix('.'), scene: scene_name }
      end

      def cmd_export_layout_vector(params)
        unless defined?(Layout::Document)
          raise 'SketchUp LayOut Ruby API (Layout::Document) is not available in this SketchUp edition.'
        end

        out_dir = params['output_dir'].to_s
        base_name = (params['base_name'] || 'proyecto_hlr').to_s
        paper_size = (params['paper_size'] || 'A3').to_s.upcase
        scale_den = (params['scale'] || 50).to_f
        scale_den = 50.0 if scale_den <= 0
        render_mode_str = (params['render_mode'] || 'vector').to_s.downcase
        scenes_req = params['scenes'].is_a?(Array) ? params['scenes'].map(&:to_s) : []
        export_pdf = params.key?('export_pdf') ? !!params['export_pdf'] : true
        export_dwg = params.key?('export_dwg') ? !!params['export_dwg'] : false

        FileUtils.mkdir_p(out_dir)
        # Ensure we have a fresh .skp snapshot on disk for Layout::SketchUpModel
        skp_path = model.path.to_s
        if skp_path.empty? || !File.exist?(skp_path) || model.modified?
          skp_path = File.join(out_dir, "#{base_name}_snapshot.skp")
          model.save_copy(skp_path)
        end

        # ISO landscape page sizes in inches (LayOut Ruby API uses inches)
        paper_in = case paper_size
                   when 'A2' then [23.3858, 16.5354]
                   when 'A1' then [33.1102, 23.3858]
                   else [16.5354, 11.6929] # A3 default
                   end

        lo_doc = Layout::Document.new
        lo_doc.page_info.width = paper_in[0]
        lo_doc.page_info.height = paper_in[1]
        lo_doc.page_info.left_margin = 0.3937
        lo_doc.page_info.right_margin = 0.3937
        lo_doc.page_info.top_margin = 0.3937
        lo_doc.page_info.bottom_margin = 0.3937

        target_scenes = scenes_req.empty? ? model.pages.map(&:name) : scenes_req
        target_scenes = [''] if target_scenes.empty?

        pages_created = []
        target_scenes.each_with_index do |sc_name, idx|
          page = idx.zero? ? lo_doc.pages.first : lo_doc.pages.add(sc_name.empty? ? "Page #{idx + 1}" : sc_name)
          page.name = sc_name unless sc_name.empty?

          margin = 0.5
          bounds = Geom::Bounds2d.new(margin, margin, paper_in[0] - 2 * margin, paper_in[1] - 2 * margin)
          su_vp = Layout::SketchUpModel.new(skp_path, bounds)

          if !sc_name.empty? && su_vp.respond_to?(:scenes)
            sc_idx = su_vp.scenes.index(sc_name)
            su_vp.current_scene = sc_idx if sc_idx
          end

          su_vp.perspective = false if su_vp.respond_to?(:perspective=)
          su_vp.scale = 1.0 / scale_den if su_vp.respond_to?(:scale=)
          if render_mode_str == 'hybrid'
            su_vp.render_mode = Layout::SketchUpModel::HYBRID_RENDER
          else
            su_vp.render_mode = Layout::SketchUpModel::VECTOR_RENDER
          end
          su_vp.line_weight = 0.35 if su_vp.respond_to?(:line_weight=)
          su_vp.render if su_vp.respond_to?(:render)

          lo_doc.add_entity(su_vp, lo_doc.layers.first, page)
          pages_created << { page: page.name, scene: sc_name, render_mode: render_mode_str, scale: "1:#{scale_den.to_i}" }
        end

        layout_path = File.join(out_dir, "#{base_name}.layout")
        lo_doc.save(layout_path)

        result = {
          layout_path: layout_path,
          skp_source: skp_path,
          paper_size: paper_size,
          render_mode: render_mode_str,
          scale: "1:#{scale_den.to_i}",
          pages: pages_created
        }

        if export_pdf
          pdf_path = File.join(out_dir, "#{base_name}.pdf")
          begin
            lo_doc.export(pdf_path)
            result[:pdf_path] = pdf_path
            result[:exported_pdf] = File.exist?(pdf_path)
          rescue StandardError => e
            result[:pdf_error] = e.message
          end
        end

        if export_dwg
          dwg_path = File.join(out_dir, "#{base_name}.dwg")
          begin
            lo_doc.export(dwg_path)
            result[:dwg_path] = dwg_path
            result[:exported_dwg] = File.exist?(dwg_path)
          rescue StandardError => e
            result[:dwg_error] = e.message
          end
        end

        result
      end

      def cmd_delete_entity(params)
        ent = find_entity_by_name_or_id(params.fetch('entity_name'))
        raise ArgumentError, "Entity not found: #{params['entity_name']}" unless ent

        deleted_name = ent.name
        ent.erase!
        { deleted: deleted_name }
      end

      def cmd_undo(_params)
        Sketchup.undo
        { status: 'undone' }
      end

      def cmd_run_ruby(params)
        code = params.fetch('code').to_s
        result = eval(code, binding, 'mcp_eval', 1) # rubocop:disable Security/Eval
        { result: result.inspect }
      end
    end
  end
end
