# frozen_string_literal: true

require 'fileutils'

module InteriorCadMcp
  # Implements SketchUp 2025 modeling, scene, viewport capture, and DXF export
  # commands. All coordinates and dimensions in params/results use METERS.
  module Commands
    ATTR_DICT = 'interior_cad_mcp'
    READ_ONLY_METHODS = %w[ping get_model_info list_entities capture_viewport export_2d_dxf].freeze

    class << self
      def dispatch(method_name, params)
        handler = "cmd_#{method_name}"
        raise ArgumentError, "Unknown SketchUp method: #{method_name}" unless respond_to?(handler, true)

        if READ_ONLY_METHODS.include?(method_name)
          send(handler, params)
        else
          model = Sketchup.active_model
          raise 'No active SketchUp model' unless model

          model.start_operation("MCP: #{method_name}", true)
          begin
            result = send(handler, params)
            model.commit_operation
            result
          rescue StandardError => e
            model.abort_operation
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

      def find_entity_by_name_or_id(identifier)
        target = identifier.to_s
        model.entities.grep(Sketchup::Group).each do |g|
          return g if g.name == target || g.persistent_id.to_s == target
        end
        model.entities.grep(Sketchup::ComponentInstance).each do |c|
          return c if c.name == target || c.persistent_id.to_s == target
        end
        nil
      end

      # --- Commands ---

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
          tags: m.layers.map(&:name),
          scenes: m.pages.map(&:name),
          bounds_m: m.bounds.empty? ? nil : bbox_to_hash(m.bounds)
        }
      end

      def cmd_list_entities(params)
        tag_filter = params['tag']
        items = []
        model.entities.each do |ent|
          next unless ent.is_a?(Sketchup::Group) || ent.is_a?(Sketchup::ComponentInstance)
          next if tag_filter && ent.layer.name != tag_filter

          items << {
            persistent_id: ent.persistent_id,
            type: ent.is_a?(Sketchup::Group) ? 'Group' : 'ComponentInstance',
            name: ent.name,
            definition: ent.respond_to?(:definition) ? ent.definition.name : nil,
            tag: ent.layer.name,
            visible: ent.visible?,
            bounds_m: bbox_to_hash(ent.bounds)
          }
        end
        { count: items.length, entities: items }
      end

      def cmd_create_tag(params)
        name = params.fetch('name').to_s.strip
        raise ArgumentError, 'Tag name cannot be empty' if name.empty?

        layer = ensure_tag(name)
        { name: layer.name, visible: layer.visible? }
      end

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

        # Build wall in local coordinates along +X (0..length_m), thickness centered on Y (-t/2..+t/2)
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

        # Persist wall geometry metadata so cut_opening works reliably at any angle
        group.set_attribute(ATTR_DICT, 'kind', 'wall')
        group.set_attribute(ATTR_DICT, 'length_m', length_m)
        group.set_attribute(ATTR_DICT, 'thickness_m', thickness)
        group.set_attribute(ATTR_DICT, 'height_m', height)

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

        # Floor slab (top surface at oz)
        floor_g = model.entities.add_group
        floor_g.name = "#{prefix}_Floor"
        floor_g.layer = ensure_tag('01_ARQ_PISO')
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

        # 4 perimeter walls (inner clear dimensions = width x depth)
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

        half_t = thickness / 2.0
        # Draw cutout rectangle on the -Y local face of the wall group
        pts = [
          Geom::Point3d.new(offset_m.m, -half_t.m, sill_m.m),
          Geom::Point3d.new((offset_m + width_m).m, -half_t.m, sill_m.m),
          Geom::Point3d.new((offset_m + width_m).m, -half_t.m, (sill_m + height_m).m),
          Geom::Point3d.new(offset_m.m, -half_t.m, (sill_m + height_m).m)
        ]

        ents = wall.entities
        cut_face = ents.add_face(pts)
        raise 'Could not create opening face on wall (verify offset/dimensions stay inside wall)' unless cut_face

        # Push inward (+Y local direction) through the full wall thickness
        push_dist = cut_face.normal.y > 0 ? thickness.m : -thickness.m
        cut_face.pushpull(push_dist)

        {
          wall: wall.name,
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

        # Optional uniform or axis-specific scaling to target size in meters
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

        # Optional hide ceiling tag for top-down plan scenes
        if params['hide_tags'].is_a?(Array)
          params['hide_tags'].each do |tname|
            lyr = model.layers[tname.to_s]
            lyr.visible = false if lyr
          end
        end

        if two_point && perspective
          # Keep architectural verticals straight by setting 2-point perspective
          Sketchup.send_action('viewPerspective:')
        end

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
        out_path = params.fetch('output_path').to_s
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
        raise "SketchUp failed to export DXF to #{out_path}" unless ok

        { output_path: out_path, scene: scene_name }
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
