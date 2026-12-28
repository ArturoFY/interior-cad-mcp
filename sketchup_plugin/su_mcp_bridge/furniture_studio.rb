# frozen_string_literal: true

module InteriorCadMcp
  # Parametric studio-grade 3D furniture & architectural accent generator (v1.6.0).
  # Builds crisp, multi-part, low-poly SketchUp 2025 geometry (clean both in SketchUp
  # and in Three.js WebGL .glb) across 14 presets and 9 interior design styles (including Gamer).
  module FurnitureStudio
    STYLE_PALETTES = {
      'minimalista' => { primary: '#E8E6E1', secondary: '#C9C5BC', accent: '#3A3A3A', metal: '#262626', led: '#FFF1D6' },
      'japandi' => { primary: '#C49A6C', secondary: '#E5DDD0', accent: '#6B5B4B', metal: '#2B2B2B', led: '#FFD9A0' },
      'japones' => { primary: '#B88958', secondary: '#EFE9DC', accent: '#4A5746', metal: '#2E2A26', led: '#FFE0A8' },
      'clasico' => { primary: '#F2EDE4', secondary: '#5C4033', accent: '#C6A355', metal: '#B89546', led: '#FFE7BD' },
      'contemporaneo' => { primary: '#8C7A6B', secondary: '#E0DCD5', accent: '#3B4252', metal: '#33363D', led: '#FFE4B5' },
      'industrial' => { primary: '#3A3D42', secondary: '#8E6240', accent: '#B85C38', metal: '#1E1F22', led: '#FFCA80' },
      'nordico' => { primary: '#DFC5A4', secondary: '#F4F2EE', accent: '#7D919B', metal: '#4A4E54', led: '#FFF2DC' },
      'wabi_sabi' => { primary: '#C8B9A6', secondary: '#A6907C', accent: '#756657', metal: '#4A423B', led: '#FFE0B2' },
      'boho_calido' => { primary: '#D8C3A5', secondary: '#E8DAC6', accent: '#C1694F', metal: '#6E5034', led: '#FFD89C' },
      'gamer' => { primary: '#1E2128', secondary: '#2A2F3A', accent: '#7C3AED', metal: '#12141A', led: '#00F0FF' }
    }.freeze

    def add_sub_box(ents, x0, y0, z0, w, d, h, mat = nil)
      return nil if w <= 0.001 || d <= 0.001 || h <= 0.001

      g = ents.add_group
      p0 = Geom::Point3d.new(x0.m, y0.m, z0.m)
      p1 = Geom::Point3d.new((x0 + w).m, y0.m, z0.m)
      p2 = Geom::Point3d.new((x0 + w).m, (y0 + d).m, z0.m)
      p3 = Geom::Point3d.new(x0.m, (y0 + d).m, z0.m)
      f = g.entities.add_face(p0, p1, p2, p3)
      if f
        f.reverse! if f.normal.z < 0
        f.pushpull(h.m)
      end
      g.material = mat if mat
      g
    end

    def add_sub_cyl(ents, cx, cy, z0, radius, h, segs = 16, mat = nil)
      return nil if radius <= 0.001 || h <= 0.001

      g = ents.add_group
      edges = g.entities.add_circle(Geom::Point3d.new(cx.m, cy.m, z0.m), Geom::Vector3d.new(0, 0, 1), radius.m, segs)
      f = g.entities.add_face(edges)
      if f
        f.reverse! if f.normal.z < 0
        f.pushpull(h.m)
      end
      g.material = mat if mat
      g
    end

    def get_hex_mat(name_prefix, hex, alpha = 1.0)
      clean = hex.to_s.strip.delete_prefix('#').upcase
      clean = 'CCCCCC' unless clean.match?(/\A[0-9A-F]{6}\z/)
      mname = "#{name_prefix}_#{clean}"
      m = model.materials[mname] || model.materials.add(mname)
      m.color = Sketchup::Color.new(clean[0..1].to_i(16), clean[2..3].to_i(16), clean[4..5].to_i(16))
      m.alpha = alpha.to_f if alpha < 0.99
      m
    end

    def cmd_create_detailed_furniture(params)
      ftype = (params['furniture_type'] || 'sofa').to_s.downcase.strip
      style = (params['style'] || 'japandi').to_s.downcase.strip.tr(' -', '_')
      pal = STYLE_PALETTES[style] || STYLE_PALETTES['japandi']

      name = (params['name'] || "#{ftype.capitalize}_#{style.capitalize}").to_s
      x = (params['x'] || 0.0).to_f
      y = (params['y'] || 0.0).to_f
      z = (params['z'] || 0.0).to_f
      rot_deg = (params['rotation_deg'] || 0.0).to_f

      mat_pri = get_hex_mat('MatPri', params['primary_hex'] || pal[:primary])
      mat_sec = get_hex_mat('MatSec', params['secondary_hex'] || pal[:secondary])
      mat_acc = get_hex_mat('MatAcc', params['accent_hex'] || pal[:accent])
      mat_met = get_hex_mat('MatMet', params['metal_hex'] || pal[:metal])
      mat_led = get_hex_mat('MatLED', params['led_hex'] || pal[:led])
      mat_glass = get_hex_mat('MatGlass', '#A8D8EA', 0.35)

      grp = model.entities.add_group
      grp.name = name
      ents = grp.entities

      default_tag = '02_MOBILIARIO'

      case ftype
      when 'sofa', 'seccional'
        w = (params['width_m'] || 2.20).to_f
        d = (params['depth_m'] || 0.90).to_f
        h = (params['height_m'] || 0.82).to_f
        leg_h = style == 'japones' ? 0.06 : 0.14
        arm_w = [0.14, w * 0.08].min
        seat_h = [0.42, h * 0.52].min
        back_d = [0.20, d * 0.24].min
        # 4 legs
        [[0.06, 0.06], [w - 0.10, 0.06], [0.06, d - 0.10], [w - 0.10, d - 0.10]].each do |lx, ly|
          add_sub_box(ents, lx, ly, 0.0, 0.04, 0.04, leg_h, mat_met)
        end
        # Base deck
        add_sub_box(ents, 0.0, 0.0, leg_h, w, d, 0.12, mat_pri)
        # Left & right armrests
        add_sub_box(ents, 0.0, 0.0, leg_h + 0.12, arm_w, d, seat_h + 0.18 - leg_h - 0.12, mat_pri)
        add_sub_box(ents, w - arm_w, 0.0, leg_h + 0.12, arm_w, d, seat_h + 0.18 - leg_h - 0.12, mat_pri)
        # Back frame
        add_sub_box(ents, arm_w, d - back_d, leg_h + 0.12, w - 2 * arm_w, back_d, h - leg_h - 0.12, mat_pri)
        # Individual seat cushions & back cushions
        seats = [[(w / 0.72).round, 2].max, 4].min
        inner_w = w - 2 * arm_w
        gap = 0.015
        cw = (inner_w - gap * (seats + 1)) / seats.to_f
        cush_h = [seat_h - leg_h - 0.12, 0.12].max
        seats.times do |i|
          cx = arm_w + gap + i * (cw + gap)
          add_sub_box(ents, cx, 0.02, leg_h + 0.12, cw, d - back_d - 0.02, cush_h, mat_sec)
          add_sub_box(ents, cx + 0.01, d - back_d - 0.14, seat_h, cw - 0.02, 0.14, h - seat_h - 0.02, mat_sec)
        end
        # 2 accent throw pillows
        add_sub_box(ents, arm_w + 0.06, d - back_d - 0.22, seat_h + 0.02, 0.36, 0.09, 0.34, mat_acc)
        add_sub_box(ents, w - arm_w - 0.42, d - back_d - 0.22, seat_h + 0.02, 0.36, 0.09, 0.34, mat_acc)

      when 'armchair', 'poltrona'
        w = (params['width_m'] || 0.82).to_f
        d = (params['depth_m'] || 0.84).to_f
        h = (params['height_m'] || 0.80).to_f
        leg_h = 0.18
        [[0.06, 0.06], [w - 0.10, 0.06], [0.06, d - 0.10], [w - 0.10, d - 0.10]].each do |lx, ly|
          add_sub_box(ents, lx, ly, 0.0, 0.04, 0.04, leg_h, mat_met)
        end
        add_sub_box(ents, 0.0, 0.0, leg_h, w, d, 0.10, mat_pri)
        add_sub_box(ents, 0.0, 0.0, leg_h + 0.10, 0.11, d, 0.32, mat_pri)
        add_sub_box(ents, w - 0.11, 0.0, leg_h + 0.10, 0.11, d, 0.32, mat_pri)
        add_sub_box(ents, 0.11, d - 0.16, leg_h + 0.10, w - 0.22, 0.16, h - leg_h - 0.10, mat_pri)
        add_sub_box(ents, 0.12, 0.02, leg_h + 0.10, w - 0.24, d - 0.19, 0.15, mat_sec)
        add_sub_box(ents, 0.14, d - 0.28, leg_h + 0.25, w - 0.28, 0.12, 0.34, mat_acc)

      when 'bed', 'cama'
        w = (params['width_m'] || 1.65).to_f
        d = (params['depth_m'] || 2.10).to_f
        h = (params['height_m'] || 1.18).to_f
        leg_h = style == 'japones' ? 0.04 : 0.12
        # Legs + platform base
        [[0.08, 0.08], [w - 0.13, 0.08], [0.08, d - 0.13], [w - 0.13, d - 0.13]].each do |lx, ly|
          add_sub_box(ents, lx, ly, 0.0, 0.05, 0.05, leg_h, mat_met)
        end
        add_sub_box(ents, 0.0, 0.0, leg_h, w, d - 0.08, 0.18, mat_pri)
        # Headboard (at back +Y)
        add_sub_box(ents, -0.04, d - 0.08, 0.0, w + 0.08, 0.08, h, mat_pri)
        if %w[japandi japones contemporaneo].include?(style)
          # Vertical architectural slats on headboard
          slat_n = [(w / 0.09).floor, 6].max
          step = w / slat_n.to_f
          slat_n.times { |i| add_sub_box(ents, i * step + 0.02, d - 0.10, 0.35, step * 0.52, 0.02, h - 0.38, mat_acc) }
        elsif style == 'gamer'
          # Backlit RGB LED glow bar along headboard top
          add_sub_box(ents, 0.02, d - 0.095, h - 0.06, w - 0.04, 0.02, 0.03, mat_led)
        end
        # Mattress
        add_sub_box(ents, 0.04, 0.04, leg_h + 0.18, w - 0.08, d - 0.16, 0.24, mat_sec)
        # Folded foot runner blanket
        add_sub_box(ents, 0.02, 0.03, leg_h + 0.18 + 0.23, w - 0.04, 0.58, 0.03, mat_acc)
        # 2 pillows (or 1 for single bed)
        p_cnt = w >= 1.30 ? 2 : 1
        pw = (w - 0.24 - 0.06 * (p_cnt - 1)) / p_cnt.to_f
        p_cnt.times do |i|
          add_sub_box(ents, 0.12 + i * (pw + 0.06), d - 0.54, leg_h + 0.42, pw, 0.38, 0.12, mat_sec)
        end

      when 'desk', 'escritorio'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 1.50).to_f
        d = (params['depth_m'] || 0.65).to_f
        h = (params['height_m'] || 0.75).to_f
        top_t = 0.03
        # Side legs / gables
        leg_t = %w[industrial gamer].include?(style) ? 0.04 : 0.025
        add_sub_box(ents, 0.02, 0.04, 0.0, leg_t, d - 0.08, h - top_t, mat_met)
        add_sub_box(ents, w - 0.02 - leg_t, 0.04, 0.0, leg_t, d - 0.08, h - top_t, mat_met)
        # Modesty back panel
        add_sub_box(ents, 0.06, d - 0.08, 0.32, w - 0.12, 0.018, h - top_t - 0.32, mat_sec)
        # Tabletop
        add_sub_box(ents, 0.0, 0.0, h - top_t, w, d, top_t, mat_pri)
        # Right-side 3-drawer pedestal when wide enough
        if w >= 1.25
          ped_w = 0.42
          px = w - ped_w - 0.05
          add_sub_box(ents, px, 0.05, 0.04, ped_w, d - 0.12, h - top_t - 0.05, mat_sec)
          3.times do |di|
            dz = 0.08 + di * ((h - top_t - 0.12) / 3.0)
            add_sub_box(ents, px + 0.01, 0.035, dz, ped_w - 0.02, 0.018, 0.18, mat_pri)
            add_sub_box(ents, px + ped_w / 2.0 - 0.05, 0.02, dz + 0.08, 0.10, 0.015, 0.018, mat_met)
          end
        end
        # Sleek monitor on stand
        mon_w = [0.62, w * 0.42].min
        add_sub_box(ents, (w - 0.18) / 2.0, d - 0.22, h, 0.18, 0.14, 0.015, mat_met)
        add_sub_box(ents, (w - 0.04) / 2.0, d - 0.17, h + 0.015, 0.04, 0.03, 0.14, mat_met)
        add_sub_box(ents, (w - mon_w) / 2.0, d - 0.15, h + 0.12, mon_w, 0.025, 0.36, mat_met)

      when 'gamer_desk', 'battlestation', 'setup_gamer'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 1.80).to_f
        d = (params['depth_m'] || 0.75).to_f
        h = (params['height_m'] || 0.75).to_f
        top_t = 0.035
        # Heavy matte-black steel legs + crossbar
        add_sub_box(ents, 0.04, 0.06, 0.0, 0.05, d - 0.12, 0.05, mat_met)
        add_sub_box(ents, w - 0.09, 0.06, 0.0, 0.05, d - 0.12, 0.05, mat_met)
        add_sub_box(ents, 0.05, d / 2.0 - 0.03, 0.05, 0.05, 0.06, h - top_t - 0.05, mat_met)
        add_sub_box(ents, w - 0.10, d / 2.0 - 0.03, 0.05, 0.05, 0.06, h - top_t - 0.05, mat_met)
        add_sub_box(ents, 0.10, d - 0.14, 0.42, w - 0.20, 0.03, 0.05, mat_met)
        # Carbon charcoal tabletop + rear RGB LED ambient bar
        add_sub_box(ents, 0.0, 0.0, h - top_t, w, d, top_t, mat_pri)
        add_sub_box(ents, 0.04, d - 0.025, h - top_t + 0.005, w - 0.08, 0.025, 0.025, mat_led)
        # Monitor riser shelf
        riser_w = [w * 0.62, 1.15].min
        rx0 = (w - riser_w) / 2.0 - 0.10
        rx0 = [0.06, rx0].max
        add_sub_box(ents, rx0, d - 0.26, h, 0.03, 0.22, 0.09, mat_met)
        add_sub_box(ents, rx0 + riser_w - 0.03, d - 0.26, h, 0.03, 0.22, 0.09, mat_met)
        add_sub_box(ents, rx0, d - 0.26, h + 0.09, riser_w, 0.22, 0.02, mat_sec)
        # Dual monitors (main + angled side monitor)
        m1_x = rx0 + 0.08
        add_sub_box(ents, m1_x, d - 0.18, h + 0.11, 0.56, 0.025, 0.34, mat_met)
        add_sub_box(ents, m1_x + 0.02, d - 0.185, h + 0.13, 0.52, 0.008, 0.30, mat_acc)
        if riser_w >= 0.95
          m2_x = m1_x + 0.60
          add_sub_box(ents, m2_x, d - 0.18, h + 0.11, 0.44, 0.025, 0.30, mat_met)
          add_sub_box(ents, m2_x + 0.02, d - 0.185, h + 0.13, 0.40, 0.008, 0.26, mat_led)
        end
        # Extended XXL mousepad + mechanical keyboard + mouse
        add_sub_box(ents, rx0 + 0.05, 0.08, h, 0.85, 0.34, 0.005, mat_met)
        add_sub_box(ents, rx0 + 0.14, 0.14, h + 0.005, 0.38, 0.14, 0.022, mat_sec)
        add_sub_box(ents, rx0 + 0.62, 0.17, h + 0.005, 0.07, 0.11, 0.03, mat_acc)
        # Tempered-glass Gaming PC Tower on right side with RGB front/side strips
        if w >= 1.45
          pc_x = w - 0.28
          add_sub_box(ents, pc_x, d - 0.50, h, 0.22, 0.44, 0.46, mat_met)
          add_sub_box(ents, pc_x - 0.005, d - 0.46, h + 0.05, 0.008, 0.36, 0.36, mat_glass)
          add_sub_box(ents, pc_x + 0.03, d - 0.505, h + 0.06, 0.02, 0.01, 0.34, mat_led)
          add_sub_box(ents, pc_x + 0.17, d - 0.505, h + 0.06, 0.02, 0.01, 0.34, mat_acc)
        end

      when 'bookshelf', 'librero', 'estante'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 1.60).to_f
        d = (params['depth_m'] || 0.36).to_f
        h = (params['height_m'] || 2.20).to_f
        t = 0.018
        plinth = 0.08
        shelves = (params['shelves'] || 5).to_i.clamp(2, 8)
        divs = (params['dividers'] || [(w / 0.55).floor - 1, 1].max).to_i.clamp(0, 5)
        # Plinth, left/right gables, top, back panel
        add_sub_box(ents, 0.0, 0.03, 0.0, w, d - 0.03, plinth, mat_pri)
        add_sub_box(ents, 0.0, 0.0, plinth, t, d, h - plinth, mat_pri)
        add_sub_box(ents, w - t, 0.0, plinth, t, d, h - plinth, mat_pri)
        add_sub_box(ents, t, 0.0, h - t, w - 2 * t, d, t, mat_pri)
        add_sub_box(ents, t, d - 0.012, plinth, w - 2 * t, 0.012, h - plinth - t, mat_sec)
        # Shelves
        step_z = (h - plinth - t) / shelves.to_f
        shelves.times do |si|
          add_sub_box(ents, t, 0.005, plinth + si * step_z, w - 2 * t, d - 0.018, t, mat_pri)
        end
        # Vertical dividers
        if divs > 0
          step_x = (w - 2 * t) / (divs + 1).to_f
          divs.times do |di|
            add_sub_box(ents, t + (di + 1) * step_x - t / 2.0, 0.01, plinth + t, t, d - 0.025, h - plinth - 2 * t, mat_pri)
          end
        end
        # Optional LED strip under top shelf for gamer/japandi/contemporaneo
        if %w[gamer japandi contemporaneo].include?(style)
          add_sub_box(ents, t + 0.04, 0.03, h - t - 0.015, w - 2 * t - 0.08, 0.015, 0.015, mat_led)
        end

      when 'tv_unit', 'mueble_tv'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 2.40).to_f
        d = (params['depth_m'] || 0.42).to_f
        h = (params['height_m'] || 2.30).to_f
        cred_h = 0.46
        float_z = 0.16
        # Floating credenza console + door seams
        add_sub_box(ents, 0.0, 0.0, float_z, w, d, cred_h, mat_pri)
        doors = [[(w / 0.60).round, 2].max, 5].min
        dw = (w - 0.012 * (doors + 1)) / doors.to_f
        doors.times do |i|
          add_sub_box(ents, 0.012 + i * (dw + 0.012), -0.018, float_z + 0.015, dw, 0.018, cred_h - 0.03, mat_sec)
        end
        # Slatted acoustic backdrop panel behind TV
        panel_z = float_z + cred_h + 0.04
        panel_h = [h - panel_z, 1.40].max
        add_sub_box(ents, 0.0, d - 0.04, panel_z, w, 0.02, panel_h, mat_met)
        slats = [(w / 0.065).floor, 10].max
        sstep = w / slats.to_f
        slats.times { |i| add_sub_box(ents, i * sstep + 0.01, d - 0.06, panel_z, sstep * 0.55, 0.02, panel_h, mat_pri) }
        # Mounted 55-65" TV + rear LED glow strip
        tv_w = [w * 0.58, 1.45].min
        tv_h = tv_w * 0.57
        tv_x = (w - tv_w) / 2.0
        tv_z = panel_z + 0.22
        add_sub_box(ents, tv_x + 0.04, d - 0.08, tv_z + 0.04, tv_w - 0.08, 0.015, tv_h - 0.08, mat_led)
        add_sub_box(ents, tv_x, d - 0.11, tv_z, tv_w, 0.03, tv_h, mat_met)

      when 'wardrobe', 'closet', 'ropero'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 2.00).to_f
        d = (params['depth_m'] || 0.60).to_f
        h = (params['height_m'] || 2.40).to_f
        plinth = 0.08
        add_sub_box(ents, 0.0, 0.04, 0.0, w, d - 0.04, plinth, mat_pri)
        add_sub_box(ents, 0.0, 0.02, plinth, w, d - 0.02, h - plinth, mat_pri)
        doors = [[(w / 0.50).round, 2].max, 6].min
        dw = (w - 0.008 * (doors + 1)) / doors.to_f
        doors.times do |i|
          dx = 0.008 + i * (dw + 0.008)
          add_sub_box(ents, dx, 0.0, plinth + 0.01, dw, 0.02, h - plinth - 0.02, mat_sec)
          hx = i.even? ? (dx + dw - 0.045) : (dx + 0.025)
          add_sub_box(ents, hx, -0.02, 0.95, 0.018, 0.02, 0.36, mat_met)
        end

      when 'dining_table', 'comedor'
        w = (params['width_m'] || 1.80).to_f
        d = (params['depth_m'] || 0.95).to_f
        h = (params['height_m'] || 0.76).to_f
        # 4 legs + apron + tabletop
        [[0.08, 0.08], [w - 0.14, 0.08], [0.08, d - 0.14], [w - 0.14, d - 0.14]].each do |lx, ly|
          add_sub_box(ents, lx, ly, 0.0, 0.06, 0.06, h - 0.04, mat_met)
        end
        add_sub_box(ents, 0.10, 0.10, h - 0.11, w - 0.20, d - 0.20, 0.07, mat_pri)
        add_sub_box(ents, 0.0, 0.0, h - 0.04, w, d, 0.04, mat_pri)
        # Matching chairs along both long sides
        chairs_side = [[(w / 0.62).floor, 2].max, 4].min
        step = w / chairs_side.to_f
        chairs_side.times do |i|
          cx = i * step + (step - 0.44) / 2.0
          # Front side chairs (-Y)
          add_sub_box(ents, cx, -0.32, 0.44, 0.44, 0.42, 0.05, mat_sec)
          add_sub_box(ents, cx, -0.32, 0.49, 0.44, 0.04, 0.36, mat_sec)
          [[cx + 0.02, -0.30], [cx + 0.38, -0.30], [cx + 0.02, 0.04], [cx + 0.38, 0.04]].each do |lx, ly|
            add_sub_box(ents, lx, ly, 0.0, 0.03, 0.03, 0.44, mat_met)
          end
          # Back side chairs (+Y)
          add_sub_box(ents, cx, d - 0.10, 0.44, 0.44, 0.42, 0.05, mat_sec)
          add_sub_box(ents, cx, d + 0.28, 0.49, 0.44, 0.04, 0.36, mat_sec)
          [[cx + 0.02, d - 0.08], [cx + 0.38, d - 0.08], [cx + 0.02, d + 0.26], [cx + 0.38, d + 0.26]].each do |lx, ly|
            add_sub_box(ents, lx, ly, 0.0, 0.03, 0.03, 0.44, mat_met)
          end
        end

      when 'coffee_table', 'mesa_centro'
        w = (params['width_m'] || 1.15).to_f
        d = (params['depth_m'] || 0.65).to_f
        h = (params['height_m'] || 0.40).to_f
        [[0.07, 0.07], [w - 0.11, 0.07], [0.07, d - 0.11], [w - 0.11, d - 0.11]].each do |lx, ly|
          add_sub_box(ents, lx, ly, 0.0, 0.04, 0.04, h - 0.04, mat_met)
        end
        add_sub_box(ents, 0.08, 0.08, 0.14, w - 0.16, d - 0.16, 0.025, mat_sec)
        add_sub_box(ents, 0.0, 0.0, h - 0.04, w, d, 0.04, mat_pri)

      when 'chair', 'silla', 'gamer_chair', 'silla_gamer'
        w = (params['width_m'] || 0.64).to_f
        d = (params['depth_m'] || 0.64).to_f
        h = (params['height_m'] || (ftype.include?('gamer') ? 1.26 : 0.86)).to_f
        if ftype.include?('gamer') || style == 'gamer'
          # 5-star pedestal + pneumatic stem + winged racing seat + headrest pillow
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.0, 0.30, 0.05, 10, mat_met)
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.05, 0.035, 0.38, 12, mat_met)
          add_sub_box(ents, 0.07, 0.08, 0.43, w - 0.14, d - 0.16, 0.09, mat_pri)
          add_sub_box(ents, 0.03, 0.16, 0.52, 0.06, 0.32, 0.18, mat_met)
          add_sub_box(ents, w - 0.09, 0.16, 0.52, 0.06, 0.32, 0.18, mat_met)
          add_sub_box(ents, 0.09, d - 0.18, 0.52, w - 0.18, 0.11, h - 0.54, mat_pri)
          # Racing accent side bolsters + lumbar & headrest pillows
          add_sub_box(ents, 0.08, d - 0.21, 0.56, 0.06, 0.05, h - 0.68, mat_acc)
          add_sub_box(ents, w - 0.14, d - 0.21, 0.56, 0.06, 0.05, h - 0.68, mat_acc)
          add_sub_box(ents, w / 2.0 - 0.13, d - 0.22, h - 0.18, 0.26, 0.06, 0.13, mat_acc)
        else
          [[0.05, 0.05], [w - 0.09, 0.05], [0.05, d - 0.09], [w - 0.09, d - 0.09]].each do |lx, ly|
            add_sub_box(ents, lx, ly, 0.0, 0.04, 0.04, 0.45, mat_met)
          end
          add_sub_box(ents, 0.04, 0.04, 0.45, w - 0.08, d - 0.08, 0.05, mat_pri)
          add_sub_box(ents, 0.04, d - 0.09, 0.50, w - 0.08, 0.05, h - 0.50, mat_sec)
        end

      when 'acoustic_panel', 'listonado', 'panel_acustico'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 2.40).to_f
        d = (params['depth_m'] || 0.045).to_f
        h = (params['height_m'] || 2.50).to_f
        # Acoustic felt backing
        add_sub_box(ents, 0.0, d - 0.015, 0.0, w, 0.015, h, mat_met)
        # Vertical slats
        slats = [(w / 0.06).floor, 8].max
        step = w / slats.to_f
        slats.times do |i|
          add_sub_box(ents, i * step + 0.008, 0.0, 0.0, step * 0.58, d - 0.015, h, mat_pri)
        end
        # Optional RGB/Warm LED edge glow bar
        if %w[gamer contemporaneo japandi].include?(style)
          add_sub_box(ents, 0.0, 0.0, h - 0.03, w, 0.02, 0.025, mat_led)
          add_sub_box(ents, 0.0, 0.0, 0.02, w, 0.02, 0.025, mat_led) if style == 'gamer'
        end

      when 'boiserie_wall', 'molduras'
        default_tag = '03_CARPINTERIA'
        w = (params['width_m'] || 3.20).to_f
        d = (params['depth_m'] || 0.03).to_f
        h = (params['height_m'] || 2.60).to_f
        # Chair rail + baseboard + framed molding panels
        add_sub_box(ents, 0.0, 0.0, 0.0, w, d, 0.12, mat_pri)
        add_sub_box(ents, 0.0, 0.0, 0.92, w, d, 0.05, mat_pri)
        add_sub_box(ents, 0.0, 0.0, h - 0.10, w, d * 1.4, 0.10, mat_pri)
        cols = [(w / 0.85).round, 2].max
        cw = (w - 0.16 * (cols + 1)) / cols.to_f
        cols.times do |ci|
          px0 = 0.16 + ci * (cw + 0.16)
          # Upper & lower molding frame strips
          [[0.22, 0.62], [1.08, h - 1.32]].each do |fz0, fh|
            next if fh < 0.25

            add_sub_box(ents, px0, 0.0, fz0, cw, 0.02, 0.035, mat_acc)
            add_sub_box(ents, px0, 0.0, fz0 + fh - 0.035, cw, 0.02, 0.035, mat_acc)
            add_sub_box(ents, px0, 0.0, fz0, 0.035, 0.02, fh, mat_acc)
            add_sub_box(ents, px0 + cw - 0.035, 0.0, fz0, 0.035, 0.02, fh, mat_acc)
          end
        end

      when 'floor_lamp', 'lampara_pie', 'pendant_lamp', 'lampara_colgante'
        default_tag = '04_ILUMINACION'
        w = (params['width_m'] || 0.40).to_f
        d = (params['depth_m'] || 0.40).to_f
        h = (params['height_m'] || (ftype.include?('pendant') || ftype.include?('colgante') ? 0.90 : 1.65)).to_f
        if ftype.include?('pendant') || ftype.include?('colgante')
          add_sub_cyl(ents, w / 2.0, d / 2.0, h - 0.04, 0.06, 0.04, 16, mat_met)
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.24, 0.008, h - 0.28, 8, mat_met)
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.04, w / 2.0, 0.22, 20, mat_pri)
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.0, w * 0.22, 0.06, 12, mat_led)
        else
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.0, w * 0.42, 0.035, 20, mat_met)
          add_sub_cyl(ents, w / 2.0, d / 2.0, 0.035, 0.015, h - 0.34, 12, mat_met)
          add_sub_cyl(ents, w / 2.0, d / 2.0, h - 0.32, w * 0.48, 0.30, 20, mat_sec)
          add_sub_cyl(ents, w / 2.0, d / 2.0, h - 0.28, w * 0.16, 0.08, 12, mat_led)
        end

      when 'plant', 'planta', 'maceta'
        default_tag = '04_DECORACION'
        w = (params['width_m'] || 0.50).to_f
        d = (params['depth_m'] || 0.50).to_f
        h = (params['height_m'] || 1.45).to_f
        mat_leaf = get_hex_mat('MatLeaf', '#4F6D4A')
        mat_bark = get_hex_mat('MatBark', '#6E5239')
        add_sub_cyl(ents, w / 2.0, d / 2.0, 0.0, w * 0.34, h * 0.28, 16, mat_sec)
        add_sub_cyl(ents, w / 2.0, d / 2.0, h * 0.26, 0.025, h * 0.45, 10, mat_bark)
        [[0.0, 0.0, 0.68, 0.20], [-0.10, 0.08, 0.58, 0.16], [0.11, -0.07, 0.62, 0.17], [0.02, 0.10, 0.78, 0.15]].each do |ox, oy, zf, rf|
          add_sub_cyl(ents, w / 2.0 + ox, d / 2.0 + oy, h * zf, w * rf * 1.4, h * 0.14, 10, mat_leaf)
        end

      when 'curtain', 'cortina', 'blackout'
        default_tag = '04_DECORACION'
        w = (params['width_m'] || 2.00).to_f
        d = (params['depth_m'] || 0.14).to_f
        h = (params['height_m'] || 2.55).to_f
        # Rod + pleated wave columns
        add_sub_cyl(ents, 0.0, d / 2.0, h - 0.04, 0.015, 0.02, 8, mat_met)
        add_sub_box(ents, 0.0, d / 2.0 - 0.015, h - 0.05, w, 0.03, 0.03, mat_met)
        pleats = [(w / 0.12).floor, 6].max
        pw = w / pleats.to_f
        pleats.times do |i|
          py = i.even? ? 0.0 : (d * 0.35)
          add_sub_box(ents, i * pw, py, 0.02, pw * 0.88, d * 0.55, h - 0.08, mat_sec)
        end

      else
        raise ArgumentError, "Unknown furniture_type '#{ftype}'. Valid: sofa, armchair, bed, desk, gamer_desk, bookshelf, tv_unit, wardrobe, dining_table, coffee_table, chair, gamer_chair, acoustic_panel, boiserie_wall, floor_lamp, pendant_lamp, plant, curtain"
      end

      # Apply placement + rotation around center/origin
      tr_pos = Geom::Transformation.translation(Geom::Point3d.new(x.m, y.m, z.m))
      tr_rot = Geom::Transformation.rotation(Geom::Point3d.new(0, 0, 0), Geom::Vector3d.new(0, 0, 1), rot_deg.degrees)
      grp.transform!(tr_pos * tr_rot)

      tag_name = (params['tag'] || default_tag).to_s
      lyr = ensure_tag(tag_name)
      grp.layer = lyr if lyr
      grp.set_attribute(ATTR_DICT, 'kind', 'furniture')
      grp.set_attribute(ATTR_DICT, 'furniture_type', ftype)
      grp.set_attribute(ATTR_DICT, 'style', style)

      saved_lib_path = nil
      if params['save_to_library_path'] && !params['save_to_library_path'].to_s.strip.empty?
        out_p = params['save_to_library_path'].to_s
        FileUtils.mkdir_p(File.dirname(out_p))
        comp = grp.to_component
        comp.name = name
        comp.definition.name = name
        comp.definition.save_as(out_p)
        saved_lib_path = out_p
        grp = comp
      end

      {
        name: grp.name,
        persistent_id: grp.persistent_id,
        furniture_type: ftype,
        style: style,
        tag: grp.layer ? grp.layer.name : tag_name,
        bounds_m: bbox_to_hash(grp.bounds),
        saved_to_library: saved_lib_path
      }
    end
  end
end
